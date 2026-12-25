import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import {
  Calculator,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileText,
  Info,
  Loader2,
  Mail,
  Save,
  Search,
  Sparkles,
  UserPlus,
  AlertTriangle,
} from 'lucide-react';
import { api, extractApiError, generateIdempotencyKey } from '../services/api';
import type {
  ClientRecord,
  MarketResearchResult,
  PortalSettings,
  QuoteRecord,
  RateCardService,
} from '../types';
import { calculateQuotePreview, formatCurrency } from '../utils/calculator';
import { formatDate, formatDateTime } from '../utils/date';
import { useToast } from '../context/ToastContext';
import { useDemo } from '../context/DemoContext';
import { ConfirmModal, type ConfirmDetailRow } from '../components/common/ConfirmModal';
import { StatusLabel } from '../components/common/StatusLabel';
import { useIntegrationStatus } from '../hooks/useIntegrationStatus';

function defaultValidUntilDate(days = 30): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

function defaultBookingDate(): string {
  const d = new Date();
  d.setDate(d.getDate() + 3);
  return d.toISOString().slice(0, 10);
}

type PendingConfirmAction =
  | {
      kind: 'send_email';
      token: string;
      verificationCode: string;
      idemKey: string;
      quoteId: string;
      recipientEmail: string;
      subject: string;
      customMessage: string;
      details: ConfirmDetailRow[];
    }
  | {
      kind: 'book_slot';
      token: string;
      idemKey: string;
      quoteId: string;
      clientId: string;
      clientEmail: string;
      startIso: string;
      endIso: string;
      timezone: string;
      meetingType: string;
      depositPaid: boolean;
      notes: string;
      details: ConfirmDetailRow[];
    };

export function QuoteBuilder() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const {
    isDemoMode,
    services: demoServices,
    clients: demoClients,
    settings: demoSettings,
    createQuote: createDemoQuote,
    addBooking: addDemoBooking,
    checkDemoAvailability,
    openEmailSimulation,
    openBookingSimulation,
  } = useDemo();
  const { gate } = useIntegrationStatus();
  const dispatchGate = gate('n8n_mcp_client');
  const gmailGate = gate('gmail');
  const calendarGate = gate('google_calendar');
  const researchGate = gate('tavily');
  const docsGate = gate('google_docs');

  // Data queries
  const { data: liveServicesData, isLoading: liveServicesLoading } = useQuery({
    queryKey: ['services', 'active'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get<{ services: RateCardService[] }>('/services?status=active');
      return res.data.services;
    },
  });

  const { data: liveClientsData, isLoading: liveClientsLoading } = useQuery({
    queryKey: ['clients'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get<{ clients: ClientRecord[] }>('/clients');
      return res.data.clients;
    },
  });

  const { data: liveSettingsData } = useQuery({
    queryKey: ['settings'],
    enabled: !isDemoMode,
    queryFn: async () => {
      const res = await api.get<{ settings: PortalSettings }>('/settings');
      return res.data.settings;
    },
  });

  const servicesData = useMemo(
    () => (isDemoMode ? demoServices.filter((s) => s.active) : liveServicesData),
    [isDemoMode, demoServices, liveServicesData]
  );
  const clientsData = useMemo(
    () => (isDemoMode ? demoClients : liveClientsData),
    [isDemoMode, demoClients, liveClientsData]
  );
  const settingsData = isDemoMode ? demoSettings || undefined : liveSettingsData;
  const servicesLoading = isDemoMode ? false : liveServicesLoading;
  const clientsLoading = isDemoMode ? false : liveClientsLoading;

  // Client selection state
  const [clientMode, setClientMode] = useState<'existing' | 'new'>('existing');
  const [selectedClientId, setSelectedClientId] = useState<string>('');
  const [newClient, setNewClient] = useState({
    full_name: '',
    company: '',
    email: '',
    phone: '',
    timezone: 'America/New_York',
    preferred_currency: 'USD',
    status: 'Lead' as 'Active' | 'Lead',
    notes: '',
  });

  // Quote configuration state
  const [selectedServiceId, setSelectedServiceId] = useState<string>('');
  const [units, setUnits] = useState<number>(1);
  const [discountPct, setDiscountPct] = useState<number>(0);
  const [marketAdjUsd, setMarketAdjUsd] = useState<number>(0);
  const [validUntil, setValidUntil] = useState<string>(() => defaultValidUntilDate(30));
  const [notes, setNotes] = useState<string>('');
  const [marketNotes, setMarketNotes] = useState<string>('');
  // Demo: simulation checkbox defaults on (clearly labelled, no external
  // call). Live: defaults OFF — dispatch requires explicit intent.
  const [dispatchToN8n, setDispatchToN8n] = useState<boolean>(false);
  const dispatchTouchedRef = useRef(false);
  useEffect(() => {
    if (!dispatchTouchedRef.current) setDispatchToN8n(isDemoMode);
  }, [isDemoMode]);

  // Market research state
  const [regionContext, setRegionContext] = useState<string>('United States');
  const [researchNotes, setResearchNotes] = useState<string>('');
  const [researchLoading, setResearchLoading] = useState<boolean>(false);
  const [researchResult, setResearchResult] = useState<MarketResearchResult | null>(null);
  const [researchError, setResearchError] = useState<string | null>(null);

  // Save & proposal state
  const [isSavingQuote, setIsSavingQuote] = useState<boolean>(false);
  const [savedQuote, setSavedQuote] = useState<QuoteRecord | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [savedIdemKey, setSavedIdemKey] = useState<string>(() => generateIdempotencyKey('quote'));

  const [isGeneratingProposal, setIsGeneratingProposal] = useState<boolean>(false);
  const [proposalMessage, setProposalMessage] = useState<string | null>(null);
  const [proposalPlaceholders, setProposalPlaceholders] = useState<Record<string, string> | null>(null);
  const [showPlaceholders, setShowPlaceholders] = useState<boolean>(false);

  // Email delivery state
  const [emailSubject, setEmailSubject] = useState<string>('');
  const [emailCustomMessage, setEmailCustomMessage] = useState<string>('');

  // Optional Kickoff booking state
  const [bookingDate, setBookingDate] = useState<string>(() => defaultBookingDate());
  const [bookingTime, setBookingTime] = useState<string>('10:00');
  const [bookingDurationHrs, setBookingDurationHrs] = useState<number>(1);
  const [bookingMeetingType, setBookingMeetingType] = useState<string>('Kickoff Call');
  const [bookingTimezone, setBookingTimezone] = useState<string>('America/New_York');
  const [bookingDepositPaid, setBookingDepositPaid] = useState<boolean>(false);
  const [bookingNotes, setBookingNotes] = useState<string>('');
  const [checkingSlot, setCheckingSlot] = useState<boolean>(false);
  const [slotStatus, setSlotStatus] = useState<{ available: boolean; message: string } | null>(null);

  // Confirmation modal state
  const [pendingAction, setPendingAction] = useState<PendingConfirmAction | null>(null);
  const [verificationCodeInput, setVerificationCodeInput] = useState<string>('');
  const [verificationError, setVerificationError] = useState<string | null>(null);
  const [isPreparingConfirm, setIsPreparingConfirm] = useState<boolean>(false);
  const [isExecutingConfirm, setIsExecutingConfirm] = useState<boolean>(false);

  // Pre-select query params if navigated from Services / Clients
  useEffect(() => {
    const paramService = searchParams.get('service');
    const paramClient = searchParams.get('client');
    if (paramService && servicesData?.some((s) => s.service_id === paramService)) {
      setSelectedServiceId(paramService);
    } else if (!selectedServiceId && servicesData && servicesData.length > 0) {
      setSelectedServiceId(servicesData[0].service_id);
    }
    if (paramClient && clientsData?.some((c) => c.client_id === paramClient)) {
      setSelectedClientId(paramClient);
      setClientMode('existing');
    } else if (!selectedClientId && clientsData && clientsData.length > 0) {
      setSelectedClientId(clientsData[0].client_id);
    }
  }, [searchParams, servicesData, clientsData, selectedServiceId, selectedClientId]);

  const selectedService = useMemo(
    () => servicesData?.find((s) => s.service_id === selectedServiceId) || null,
    [servicesData, selectedServiceId]
  );

  const selectedClient = useMemo(
    () => clientsData?.find((c) => c.client_id === selectedClientId) || null,
    [clientsData, selectedClientId]
  );

  useEffect(() => {
    if (selectedService) {
      setUnits((prev) => (prev < selectedService.min_units ? selectedService.min_units : prev));
    }
  }, [selectedService]);

  useEffect(() => {
    if (selectedClient) {
      setBookingTimezone(selectedClient.timezone || 'America/New_York');
    }
  }, [selectedClient]);

  useEffect(() => {
    if (savedQuote) {
      setEmailSubject(`Quote Proposal ${savedQuote.quote_id} - ${savedQuote.service_name}`);
    }
  }, [savedQuote]);

  // Reset idempotency key when form inputs change after saving
  useEffect(() => {
    setSavedIdemKey(generateIdempotencyKey('quote'));
  }, [selectedClientId, clientMode, selectedServiceId, units, discountPct, marketAdjUsd, validUntil]);

  const calculation = useMemo(() => {
    if (!selectedService) return null;
    return calculateQuotePreview({
      base_rate_usd: selectedService.base_rate_usd,
      units,
      min_units: selectedService.min_units,
      discount_pct: discountPct,
      market_adj_usd: marketAdjUsd,
      tax_rate_pct: selectedService.tax_rate_pct,
      max_positive_adj_usd: settingsData?.quotes.max_positive_market_adj_usd ?? 10000,
      max_negative_adj_usd: settingsData?.quotes.max_negative_market_adj_usd ?? -5000,
    });
  }, [selectedService, units, discountPct, marketAdjUsd, settingsData]);

  const handleRunResearch = async () => {
    if (!selectedService) return;
    if (isDemoMode) {
      const low = Math.round(selectedService.base_rate_usd * 0.9);
      const high = Math.round(selectedService.base_rate_usd * 1.25);
      const suggested = Math.round(selectedService.base_rate_usd * 0.08);
      const sample: MarketResearchResult = {
        ok: true,
        service_id: selectedService.service_id,
        service_name: selectedService.service_name,
        base_rate_usd: selectedService.base_rate_usd,
        market_rate_range: `${formatCurrency(low)} – ${formatCurrency(high)} / ${selectedService.unit}`,
        summary: `Demo sample benchmark for ${regionContext.trim() || 'your target market'} (simulated — no external Tavily or n8n call made).`,
        findings: [
          `Demo mode sample only: typical mid-market quotes cluster around ${formatCurrency(selectedService.base_rate_usd)} – ${formatCurrency(high)}.`,
          'In the live workspace, this runs Tavily market research when connected.',
        ],
        sources: [],
        suggested_market_adj_usd: suggested,
        researched_at: new Date().toISOString(),
        source_mode: 'unavailable',
      };
      setResearchError(null);
      setResearchResult(sample);
      toast(
        'info',
        'Simulated market benchmark (demo)',
        `Sample range: ${sample.market_rate_range} (no live API called).`
      );
      return;
    }

    setResearchLoading(true);
    setResearchError(null);
    setResearchResult(null);
    try {
      const res = await api.post<MarketResearchResult>('/research/market-rate', {
        service_id: selectedService.service_id,
        region_context: regionContext.trim() || undefined,
        notes: researchNotes.trim() || undefined,
      });
      setResearchResult(res.data);
      toast(
        'success',
        'Market research completed',
        `Range: ${res.data.market_rate_range} · Suggested adj: ${formatCurrency(res.data.suggested_market_adj_usd)}`
      );
    } catch (err) {
      const message = extractApiError(err, 'Live market research failed.');
      setResearchError(message);
      toast('error', 'Market research unavailable', message);
    } finally {
      setResearchLoading(false);
    }
  };

  const handleApplySuggestion = () => {
    if (!researchResult) return;
    setMarketAdjUsd(researchResult.suggested_market_adj_usd);
    const noteLines = [
      `Range: ${researchResult.market_rate_range}`,
      researchResult.summary,
    ]
      .filter(Boolean)
      .join(' — ');
    setMarketNotes(noteLines.slice(0, 300));
    toast(
      'info',
      'Applied market adjustment',
      `Set adjustment to ${formatCurrency(researchResult.suggested_market_adj_usd)}.`
    );
  };

  const handleSaveQuote = async () => {
    if (!selectedService || !calculation?.valid) {
      toast('warning', 'Review quote inputs', calculation?.error || 'Select an active service.');
      return;
    }

    if (clientMode === 'existing' && !selectedClientId) {
      toast('warning', 'Select a client', 'Choose an existing client or switch to New Client.');
      return;
    }
    if (clientMode === 'new' && (!newClient.full_name.trim() || !newClient.email.trim())) {
      toast('warning', 'Missing client details', 'Full name and email are required.');
      return;
    }

    if (isDemoMode) {
      const res = createDemoQuote({
        ...(clientMode === 'existing' ? { client_id: selectedClientId } : { new_client: newClient }),
        service_id: selectedService.service_id,
        units,
        discount_pct: discountPct,
        market_adj_usd: marketAdjUsd,
        valid_until: validUntil,
        notes: notes.trim(),
        market_notes: marketNotes.trim() || undefined,
      });
      if (!res.ok) {
        toast('error', 'Could not save quote', res.error);
        return;
      }
      setSavedQuote(res.quote);
      setSavedNotice(
        'Saved in your browser session (demo mode). Live Google Sheets and n8n are untouched.'
      );
      setProposalMessage(null);
      setProposalPlaceholders(null);
      toast(
        'success',
        `Quote ${res.quote.quote_id} saved (demo session)`,
        `Total: ${formatCurrency(res.quote.total_usd)} for ${res.quote.client_name}.`
      );
      return;
    }

    setIsSavingQuote(true);
    setSavedNotice(null);
    setProposalMessage(null);
    setProposalPlaceholders(null);

    try {
      const payload = {
        ...(clientMode === 'existing' ? { client_id: selectedClientId } : { new_client: newClient }),
        service_id: selectedService.service_id,
        units,
        discount_pct: discountPct,
        market_adj_usd: marketAdjUsd,
        valid_until: validUntil,
        notes: notes.trim(),
        market_notes: marketNotes.trim() || undefined,
        dispatch_to_n8n: dispatchToN8n,
      };

      const res = await api.post<{
        ok: boolean;
        execution_mode: 'demo' | 'n8n_live';
        quote: QuoteRecord;
        sheets_sync?: { ok: boolean; synced: boolean; skipped?: boolean; action?: string; error?: string };
        n8n_verification?: string;
        notice: string;
      }>('/quotes', payload, {
        headers: { 'Idempotency-Key': savedIdemKey },
      });

      setSavedQuote(res.data.quote);
      setSavedNotice(res.data.notice);
      queryClient.invalidateQueries({ queryKey: ['quotes'] });
      queryClient.invalidateQueries({ queryKey: ['clients'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-analytics'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] });

      if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
        toast(
          'warning',
          `Quote ${res.data.quote.quote_id} saved to your workspace — Sheets write failed`,
          res.data.sheets_sync.error || res.data.notice
        );
      } else if (dispatchToN8n && res.data.execution_mode !== 'n8n_live') {
        toast(
          'warning',
          `Quote ${res.data.quote.quote_id} saved to your workspace`,
          res.data.notice ||
            res.data.n8n_verification ||
            'n8n did not confirm the workflow completed.'
        );
      } else if (res.data.execution_mode === 'n8n_live' || res.data.sheets_sync?.synced) {
        toast(
          'success',
          `Quote ${res.data.quote.quote_id} saved`,
          res.data.notice
        );
      } else {
        toast(
          'info',
          `Quote ${res.data.quote.quote_id} saved to your workspace`,
          res.data.notice || 'Send it from Quotes when ready.'
        );
      }
    } catch (err) {
      toast('error', 'Failed to save quote', extractApiError(err));
    } finally {
      setIsSavingQuote(false);
    }
  };

  const handleGenerateProposal = async () => {
    if (!savedQuote) return;
    if (isDemoMode) {
      setProposalMessage(
        'Demo simulation — no real record, document, or workflow call will be made. Previewing template placeholders below.'
      );
      setProposalPlaceholders({
        '{{quote_id}}': savedQuote.quote_id,
        '{{client_name}}': savedQuote.client_name,
        '{{company}}': savedQuote.client_company,
        '{{email}}': savedQuote.client_email,
        '{{service_name}}': savedQuote.service_name,
        '{{units}}': String(savedQuote.units),
        '{{subtotal_usd}}': formatCurrency(savedQuote.subtotal_usd),
        '{{tax_usd}}': formatCurrency(savedQuote.tax_usd),
        '{{total_usd}}': formatCurrency(savedQuote.total_usd),
        '{{valid_until}}': formatDate(savedQuote.valid_until),
      });
      setShowPlaceholders(true);
      toast('info', 'Proposal preview ready (demo)', 'Demo simulation — no real document was created.');
      return;
    }

    setIsGeneratingProposal(true);
    setProposalMessage(null);
    setProposalPlaceholders(null);
    try {
      const res = await api.post<{
        ok: boolean;
        doc_url?: string;
        message?: string;
        placeholders?: Record<string, string>;
      }>(`/quotes/${savedQuote.quote_id}/proposal`);

      if (res.data.doc_url) {
        setSavedQuote((prev) => (prev ? { ...prev, doc_url: res.data.doc_url! } : prev));
        setProposalMessage(res.data.message || 'Proposal document created in Google Docs.');
        toast('success', 'Proposal created', 'Google Docs proposal link attached.');
      } else {
        setProposalMessage(
          'No Google Docs URL was returned. Placeholder preview is available below.'
        );
      }
      if (res.data.placeholders) {
        setProposalPlaceholders(res.data.placeholders);
      }
    } catch (err) {
      if (axios.isAxiosError(err) && err.response?.data) {
        const data = err.response.data as {
          code?: string;
          error?: string;
          placeholders?: Record<string, string>;
        };
        setProposalMessage(
          data.error ||
            'Connect Google Docs in Integrations to generate proposal documents.'
        );
        if (data.placeholders) {
          setProposalPlaceholders(data.placeholders);
          setShowPlaceholders(true);
        }
        toast(
          'info',
          'Google Docs not configured',
          'No document URL was fabricated. Showing placeholder preview.'
        );
      } else {
        toast('error', 'Proposal request failed', extractApiError(err));
      }
    } finally {
      setIsGeneratingProposal(false);
    }
  };

  const handlePrepareSendEmail = async () => {
    if (!savedQuote) return;
    if (!savedQuote.client_email) {
      toast('warning', 'Missing recipient email', 'Client has no email address on file.');
      return;
    }
    if (isDemoMode) {
      openEmailSimulation({
        quote: savedQuote,
        recipientEmail: savedQuote.client_email,
        subject: emailSubject.trim() || `Quote Proposal ${savedQuote.quote_id} - ${savedQuote.service_name}`,
        customMessage: emailCustomMessage.trim(),
        onSimulateConfirm: () => {
          setSavedQuote((prev) =>
            prev
              ? {
                  ...prev,
                  status: prev.status === 'Approved' ? 'Approved' : 'Sent',
                  sent_at: new Date().toISOString(),
                }
              : prev
          );
        },
      });
      return;
    }
    setIsPreparingConfirm(true);
    try {
      const res = await api.post<{ confirmation_token: string; verification_code?: string }>(
        '/confirmations',
        {
          action: 'send_quote_email',
          payload: {
            quote_id: savedQuote.quote_id,
            recipient_email: savedQuote.client_email,
            total_usd: savedQuote.total_usd,
            subject: emailSubject.trim(),
            custom_message: emailCustomMessage.trim() || null,
            dispatch_to_n8n: true,
          },
        }
      );
      setVerificationCodeInput('');
      setVerificationError(null);
      setPendingAction({
        kind: 'send_email',
        token: res.data.confirmation_token,
        verificationCode: res.data.verification_code || '',
        idemKey: generateIdempotencyKey('send_email'),
        quoteId: savedQuote.quote_id,
        recipientEmail: savedQuote.client_email,
        subject: emailSubject.trim(),
        customMessage: emailCustomMessage.trim(),
        details: [
          { label: 'Quote ID', value: savedQuote.quote_id, mono: true },
          { label: 'Recipient', value: savedQuote.client_email },
          { label: 'Subject', value: emailSubject.trim() },
          { label: 'Total Amount', value: formatCurrency(savedQuote.total_usd), mono: true },
          {
            label: 'Proposal Doc',
            value: savedQuote.doc_url ? 'Attached (Google Docs)' : 'Not attached',
          },
        ],
      });
    } catch (err) {
      toast('error', 'Could not prepare email confirmation', extractApiError(err));
    } finally {
      setIsPreparingConfirm(false);
    }
  };

  const buildBookingIsoRange = (): { startIso: string; endIso: string } | null => {
    if (!bookingDate || !bookingTime) return null;
    const start = new Date(`${bookingDate}T${bookingTime}:00`);
    if (Number.isNaN(start.getTime())) return null;
    const end = new Date(start.getTime() + bookingDurationHrs * 3600 * 1000);
    return { startIso: start.toISOString(), endIso: end.toISOString() };
  };

  const handleCheckAvailability = async () => {
    const range = buildBookingIsoRange();
    if (!range) {
      toast('warning', 'Invalid date or time', 'Choose a valid kickoff date and time.');
      return;
    }
    if (isDemoMode) {
      const check = checkDemoAvailability(range.startIso, range.endIso);
      setSlotStatus({ available: check.available, message: check.message });
      return;
    }
    setCheckingSlot(true);
    setSlotStatus(null);
    try {
      const res = await api.post<{ available: boolean; message: string }>(
        '/bookings/availability',
        {
          start_iso: range.startIso,
          end_iso: range.endIso,
          timezone: bookingTimezone,
        }
      );
      setSlotStatus({ available: res.data.available, message: res.data.message });
    } catch (err) {
      toast('error', 'Availability check failed', extractApiError(err));
    } finally {
      setCheckingSlot(false);
    }
  };

  const handlePrepareBooking = async () => {
    if (!savedQuote) return;
    if (!savedQuote.client_email) {
      toast('warning', 'Missing client email', 'Client has no email address on file.');
      return;
    }
    const range = buildBookingIsoRange();
    if (!range) {
      toast('warning', 'Invalid date or time', 'Choose a valid kickoff date and time.');
      return;
    }
    const { startIso, endIso } = range;
    if (isDemoMode) {
      openBookingSimulation({
        summary: bookingMeetingType.trim() || 'Kickoff Call',
        attendeeName: savedQuote.client_name,
        attendeeEmail: savedQuote.client_email,
        quoteId: savedQuote.quote_id,
        startIso,
        endIso,
        timezone: bookingTimezone,
        depositPaid: bookingDepositPaid,
        notes: bookingNotes.trim(),
        onSimulateConfirm: () => {
          const res = addDemoBooking({
            client_id: savedQuote.client_id,
            client_email: savedQuote.client_email,
            quote_id: savedQuote.quote_id,
            start_iso: startIso,
            end_iso: endIso,
            timezone: bookingTimezone,
            meeting_type: bookingMeetingType.trim() || 'Kickoff Call',
            deposit_paid: bookingDepositPaid,
            notes: bookingNotes.trim(),
          });
          if (!res.ok) {
            toast('error', 'Booking failed', res.error);
          }
        },
      });
      return;
    }
    setIsPreparingConfirm(true);
    try {
      const res = await api.post<{ confirmation_token: string }>('/confirmations', {
        action: 'book_calendar_slot',
        payload: {
          quote_id: savedQuote.quote_id,
          client_id: savedQuote.client_id,
          client_email: savedQuote.client_email,
          start_iso: startIso,
          end_iso: endIso,
          timezone: bookingTimezone,
          meeting_type: bookingMeetingType.trim(),
          deposit_paid: bookingDepositPaid,
          notes: bookingNotes.trim(),
          dispatch_to_n8n: true,
        },
      });
      setPendingAction({
        kind: 'book_slot',
        token: res.data.confirmation_token,
        idemKey: generateIdempotencyKey('book_slot'),
        quoteId: savedQuote.quote_id,
        clientId: savedQuote.client_id,
        clientEmail: savedQuote.client_email,
        startIso,
        endIso,
        timezone: bookingTimezone,
        meetingType: bookingMeetingType.trim(),
        depositPaid: bookingDepositPaid,
        notes: bookingNotes.trim(),
        details: [
          { label: 'Quote ID', value: savedQuote.quote_id, mono: true },
          { label: 'Client Email', value: savedQuote.client_email },
          { label: 'Meeting Type', value: bookingMeetingType.trim() },
          {
            label: 'Start',
            value: `${formatDateTime(startIso, { timeZone: bookingTimezone })} (${bookingTimezone})`,
            mono: true,
          },
          { label: 'Duration', value: `${bookingDurationHrs} hr`, mono: true },
        ],
      });
    } catch (err) {
      toast('error', 'Could not prepare booking confirmation', extractApiError(err));
    } finally {
      setIsPreparingConfirm(false);
    }
  };

  const handleExecuteConfirm = async () => {
    if (!pendingAction) return;
    setIsExecutingConfirm(true);
    setVerificationError(null);
    try {
      if (pendingAction.kind === 'send_email') {
        const res = await api.post<{
          ok: boolean;
          quote: QuoteRecord;
          sheets_sync?: { ok: boolean; error?: string };
          message: string;
        }>(
          `/quotes/${pendingAction.quoteId}/send`,
          {
            confirmation_token: pendingAction.token,
            verification_code: verificationCodeInput.trim(),
            recipient_email: pendingAction.recipientEmail,
            subject: pendingAction.subject,
            custom_message: pendingAction.customMessage || undefined,
            dispatch_to_n8n: true,
          },
          { headers: { 'Idempotency-Key': pendingAction.idemKey } }
        );
        setSavedQuote(res.data.quote);
        queryClient.invalidateQueries({ queryKey: ['quotes'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard-analytics'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] });
        if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
          toast('warning', 'Quote sent (Sheets sync failed)', res.data.message);
        } else {
          toast('success', 'Quote email sent', res.data.message);
        }
      } else {
        const res = await api.post<{
          ok: boolean;
          booking: { booking_id: string; calendar_event_id: string };
          sheets_sync?: { ok: boolean; error?: string };
          message: string;
        }>(
          '/bookings',
          {
            confirmation_token: pendingAction.token,
            client_id: pendingAction.clientId,
            client_email: pendingAction.clientEmail,
            quote_id: pendingAction.quoteId,
            start_iso: pendingAction.startIso,
            end_iso: pendingAction.endIso,
            timezone: pendingAction.timezone,
            meeting_type: pendingAction.meetingType,
            deposit_paid: pendingAction.depositPaid,
            notes: pendingAction.notes,
            dispatch_to_n8n: true,
          },
          { headers: { 'Idempotency-Key': pendingAction.idemKey } }
        );
        queryClient.invalidateQueries({ queryKey: ['bookings'] });
        queryClient.invalidateQueries({ queryKey: ['quotes'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard-analytics'] });
        queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] });
        if (res.data.sheets_sync && res.data.sheets_sync.ok === false) {
          toast('warning', 'Booking saved (Sheets sync failed)', res.data.message);
        } else {
          toast('success', 'Booking confirmed', res.data.message);
        }
      }
      setPendingAction(null);
      setVerificationCodeInput('');
      setVerificationError(null);
    } catch (err) {
      const resp = (err as { response?: { data?: { code?: string; error?: string } } })?.response;
      const errCode = resp?.data?.code;
      if (errCode === 'VERIFICATION_CODE_INVALID' || errCode === 'VERIFICATION_CODE_REQUIRED') {
        setVerificationError(resp?.data?.error || extractApiError(err));
        return;
      }
      toast('error', 'Action not completed', extractApiError(err));
    } finally {
      setIsExecutingConfirm(false);
    }
  };

  return (
    <div className="space-y-6 pb-24 xl:pb-0">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Quote Builder
          </h1>
          <p className="mt-1 text-sm text-[#64748B] dark:text-[#94A3B8]">
            {isDemoMode
              ? 'Sample pricing, simulated market research, and simulated client emails.'
              : 'Deterministic pricing, market rate research, and human-confirmed client emails.'}
          </p>
        </div>
        <button
          type="button"
          onClick={() => navigate('/quotes')}
          className="inline-flex items-center gap-1.5 self-start sm:self-auto rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3.5 py-2 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
        >
          <FileText className="w-3.5 h-3.5" />
          View All Quotes
        </button>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        {/* Left column: Form + Research + Post-Save actions */}
        <div className="xl:col-span-7 space-y-6">
          {/* 1. Client Details */}
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-4">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                1. Client
              </h2>
              <div className="inline-flex rounded-md border border-[#E2E8F0] dark:border-[#273449] p-0.5 bg-[#F8FAFC] dark:bg-[#0B1120]">
                <button
                  type="button"
                  onClick={() => setClientMode('existing')}
                  className={`px-3 py-1 text-xs font-medium rounded transition-colors ${
                    clientMode === 'existing'
                      ? 'bg-white dark:bg-[#172033] text-[#0F172A] dark:text-[#F8FAFC] shadow-xs'
                      : 'text-[#64748B] dark:text-[#94A3B8]'
                  }`}
                >
                  Existing
                </button>
                <button
                  type="button"
                  onClick={() => setClientMode('new')}
                  className={`inline-flex items-center gap-1 px-3 py-1 text-xs font-medium rounded transition-colors ${
                    clientMode === 'new'
                      ? 'bg-white dark:bg-[#172033] text-[#0F172A] dark:text-[#F8FAFC] shadow-xs'
                      : 'text-[#64748B] dark:text-[#94A3B8]'
                  }`}
                >
                  <UserPlus className="w-3 h-3" />
                  New Client
                </button>
              </div>
            </div>

            {clientMode === 'existing' ? (
              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8]">
                  Select client
                </label>
                <select
                  value={selectedClientId}
                  onChange={(e) => setSelectedClientId(e.target.value)}
                  disabled={clientsLoading}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC] focus:outline-none focus:ring-2 focus:ring-[#3B82F6]/40"
                >
                  {(clientsData || []).length === 0 && (
                    <option value="" disabled>
                      No clients yet — add a new client instead
                    </option>
                  )}
                  {(clientsData || []).map((c, idx) => (
                    <option key={`${c.client_id}-${idx}`} value={c.client_id}>
                      {c.full_name} {c.company ? `— ${c.company}` : ''} ({c.email})
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Full Name *
                  </label>
                  <input
                    type="text"
                    value={newClient.full_name}
                    onChange={(e) => setNewClient((p) => ({ ...p, full_name: e.target.value }))}
                    placeholder="Jordan Patel"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Company
                  </label>
                  <input
                    type="text"
                    value={newClient.company}
                    onChange={(e) => setNewClient((p) => ({ ...p, company: e.target.value }))}
                    placeholder="Northstar Ops"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Email *
                  </label>
                  <input
                    type="email"
                    value={newClient.email}
                    onChange={(e) => setNewClient((p) => ({ ...p, email: e.target.value }))}
                    placeholder="jordan@northstar.io"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                    Timezone
                  </label>
                  <input
                    type="text"
                    value={newClient.timezone}
                    onChange={(e) => setNewClient((p) => ({ ...p, timezone: e.target.value }))}
                    placeholder="America/New_York"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
              </div>
            )}
          </section>

          {/* 2. Service & Pricing Parameters */}
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-4">
            <div className="flex items-center gap-2">
              <Calculator className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
              <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                2. Service & Quote Parameters
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="sm:col-span-2">
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Active Service
                </label>
                <select
                  value={selectedServiceId}
                  onChange={(e) => setSelectedServiceId(e.target.value)}
                  disabled={servicesLoading}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                >
                  {(servicesData || []).length === 0 && (
                    <option value="" disabled>
                      No active services available
                    </option>
                  )}
                  {(servicesData || []).map((s) => (
                    <option key={s.service_id} value={s.service_id}>
                      {s.service_id} — {s.service_name} ({formatCurrency(s.base_rate_usd)}/{s.unit})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Units ({selectedService?.unit || 'unit'})
                  {selectedService ? ` · min ${selectedService.min_units}` : ''}
                </label>
                <input
                  type="number"
                  min={selectedService?.min_units ?? 1}
                  step={1}
                  value={units}
                  onChange={(e) => setUnits(Number(e.target.value))}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Discount (%)
                </label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step={0.5}
                  value={discountPct}
                  onChange={(e) => setDiscountPct(Number(e.target.value))}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Market Adjustment (USD)
                </label>
                <input
                  type="number"
                  step={25}
                  value={marketAdjUsd}
                  onChange={(e) => setMarketAdjUsd(Number(e.target.value))}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Valid Until
                </label>
                <input
                  type="date"
                  value={validUntil}
                  onChange={(e) => setValidUntil(e.target.value)}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>

              <div className="sm:col-span-2">
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Scope Notes
                </label>
                <textarea
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Optional scope assumptions, milestones, or client notes..."
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>

              <div className="sm:col-span-2">
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Market Notes
                </label>
                <textarea
                  rows={2}
                  value={marketNotes}
                  onChange={(e) => setMarketNotes(e.target.value)}
                  placeholder="Populated automatically when applying market research, or enter manually..."
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-2 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
            </div>

            <label className="flex items-start gap-2.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] p-3 cursor-pointer">
              <input
                type="checkbox"
                checked={dispatchToN8n}
                disabled={!isDemoMode && !dispatchGate.allowed}
                onChange={(e) => {
                  dispatchTouchedRef.current = true;
                  setDispatchToN8n(e.target.checked);
                }}
                className="mt-0.5 rounded border-slate-300 text-[#172554] focus:ring-[#3B82F6] disabled:opacity-50"
              />
              <div className="text-xs leading-relaxed">
                <span className="font-medium text-[#0F172A] dark:text-[#F8FAFC]">
                  {isDemoMode
                    ? 'Simulate n8n/Sheets dispatch (demo)'
                    : 'Also dispatch to n8n and save the draft to Google Sheets'}
                </span>
                <p className="text-[#64748B] dark:text-[#94A3B8] mt-0.5">
                  {isDemoMode
                    ? 'Demo simulation — no real record, document, or workflow call will be made. The quote is saved in this browser session only.'
                    : !dispatchGate.allowed
                      ? dispatchGate.reason
                      : 'Off by default. Tick this only when you want the live workflow to run; the quote is only marked live after n8n confirms.'}
                </p>
              </div>
            </label>
          </section>

          {/* 3. Market Rate Research */}
          <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-4">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Search className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
                <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                  {isDemoMode ? '3. Market Rate Research (simulated in demo)' : '3. Market Rate Research (Tavily)'}
                </h2>
              </div>
              <button
                type="button"
                onClick={handleRunResearch}
                disabled={researchLoading || !selectedService || (!isDemoMode && !researchGate.allowed)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:border-[#3B82F6] disabled:opacity-50 transition-colors"
              >
                {researchLoading ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Sparkles className="w-3.5 h-3.5 text-[#3B82F6] dark:text-[#60A5FA]" />
                )}
                {researchLoading ? 'Researching…' : 'Run Research'}
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Region / Market Context
                </label>
                <input
                  type="text"
                  value={regionContext}
                  onChange={(e) => setRegionContext(e.target.value)}
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#64748B] dark:text-[#94A3B8] mb-1">
                  Research Notes (optional)
                </label>
                <input
                  type="text"
                  value={researchNotes}
                  onChange={(e) => setResearchNotes(e.target.value)}
                  placeholder="Enterprise tier, rush turnaround..."
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
              </div>
            </div>

            {researchError && (
              <div className="rounded-md border border-amber-200 dark:border-amber-900/50 bg-amber-50/60 dark:bg-amber-950/20 p-3 text-xs text-amber-800 dark:text-amber-300 flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{researchError}</span>
              </div>
            )}

            {researchResult && (
              <div className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">Market Rate Range</p>
                    <p className="text-sm font-semibold font-mono text-[#0F172A] dark:text-[#F8FAFC]">
                      {researchResult.market_rate_range}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                      Suggested Adjustment
                    </p>
                    <p className="text-sm font-semibold font-mono text-[#0F172A] dark:text-[#F8FAFC]">
                      {researchResult.suggested_market_adj_usd >= 0 ? '+' : ''}
                      {formatCurrency(researchResult.suggested_market_adj_usd)}
                    </p>
                  </div>
                </div>

                {researchResult.summary && (
                  <p className="text-xs leading-relaxed text-[#0F172A] dark:text-[#F8FAFC]">
                    {researchResult.summary}
                  </p>
                )}

                {researchResult.findings.length > 0 && (
                  <ul className="list-disc pl-4 space-y-1 text-xs text-[#64748B] dark:text-[#94A3B8]">
                    {researchResult.findings.map((finding, idx) => (
                      <li key={idx}>{finding}</li>
                    ))}
                  </ul>
                )}

                {researchResult.sources.length > 0 && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {researchResult.sources.map((src) => (
                      <a
                        key={src.url}
                        href={src.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-[#3B82F6] dark:text-[#60A5FA] hover:underline"
                      >
                        {src.title}
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    ))}
                  </div>
                )}

                <div className="pt-1">
                  <button
                    type="button"
                    onClick={handleApplySuggestion}
                    className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] transition-colors"
                  >
                    Apply Suggested Adjustment ({formatCurrency(researchResult.suggested_market_adj_usd)})
                  </button>
                </div>
              </div>
            )}
          </section>

          {/* Post-save workflow actions */}
          {savedQuote && (
            <section className="rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 text-[#16A34A]" />
                    <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                      Saved Quote {savedQuote.quote_id}
                    </h2>
                    <StatusLabel label={savedQuote.status} />
                  </div>
                  {savedNotice && (
                    <p
                      className={`mt-1 text-xs leading-relaxed ${
                        savedQuote.execution_mode === 'n8n_live'
                          ? 'text-[#16A34A] dark:text-[#4ADE80]'
                          : 'text-[#D97706] dark:text-[#FBBF24]'
                      }`}
                    >
                      {savedNotice}
                    </p>
                  )}
                </div>
                <span className="font-mono text-[11px] text-[#64748B] dark:text-[#94A3B8]">
                  {savedQuote.execution_mode === 'n8n_live' ? 'n8n Live' : 'Demo Mode'}
                </span>
              </div>

              {/* Proposal generation (NO n8n call, honest not-configured state) */}
              <div className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-xs font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                      Google Docs Proposal
                    </h3>
                    <p className="text-[11px] text-[#64748B] dark:text-[#94A3B8] mt-0.5">
{isDemoMode
                        ? 'Demo simulation — no real record, document, or workflow call will be made.'
                        : !docsGate.allowed
                          ? docsGate.reason
                          : 'Generate a proposal document from your Google Docs template.'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={handleGenerateProposal}
                    disabled={isGeneratingProposal || (!isDemoMode && !docsGate.allowed)}
                    title={!isDemoMode && !docsGate.allowed ? (docsGate.reason ?? undefined) : undefined}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] px-3 py-1.5 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:border-[#3B82F6] disabled:opacity-50"
                  >
                    {isGeneratingProposal ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <FileText className="w-3.5 h-3.5" />
                    )}
                    {isDemoMode ? 'Preview Proposal (demo)' : 'Prepare Proposal'}
                  </button>
                </div>

                {savedQuote.doc_url && (
                  <a
                    href={savedQuote.doc_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-[#3B82F6] dark:text-[#60A5FA] hover:underline"
                  >
                    Open Google Docs Proposal
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                )}

                {proposalMessage && (
                  <div className="flex items-start gap-2 rounded border border-amber-200 dark:border-amber-900/50 bg-amber-50/70 dark:bg-amber-950/20 p-2.5 text-xs text-amber-900 dark:text-amber-200">
                    <Info className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    <span>{proposalMessage}</span>
                  </div>
                )}

                {proposalPlaceholders && (
                  <div className="space-y-2">
                    <button
                      type="button"
                      onClick={() => setShowPlaceholders((v) => !v)}
                      className="inline-flex items-center gap-1 text-xs font-medium text-[#64748B] dark:text-[#94A3B8] hover:text-[#0F172A] dark:hover:text-[#F8FAFC]"
                    >
                      {showPlaceholders ? (
                        <ChevronUp className="w-3.5 h-3.5" />
                      ) : (
                        <ChevronDown className="w-3.5 h-3.5" />
                      )}
                      {showPlaceholders ? 'Hide' : 'Show'} template placeholder preview (
                      {Object.keys(proposalPlaceholders).length} fields)
                    </button>
                    {showPlaceholders && (
                      <div className="max-h-56 overflow-y-auto rounded border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] divide-y divide-[#E2E8F0] dark:divide-[#273449]">
                        {Object.entries(proposalPlaceholders).map(([k, v]) => (
                          <div key={k} className="grid grid-cols-12 gap-2 px-3 py-1.5 text-xs">
                            <span className="col-span-5 font-mono text-[#64748B] dark:text-[#94A3B8] truncate">
                              {k}
                            </span>
                            <span className="col-span-7 text-[#0F172A] dark:text-[#F8FAFC] break-words">
                              {v}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Send quote email */}
              <div className="space-y-3 border-t border-[#E2E8F0] dark:border-[#273449] pt-4">
                <div className="flex items-center gap-2">
                  <Mail className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
                  <h3 className="text-xs font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                    {isDemoMode ? 'Send Quote Email (demo simulation)' : 'Send Quote Email (Confirmation Required)'}
                  </h3>
                </div>
                {!isDemoMode && !gmailGate.allowed && (
                  <p className="text-xs text-[#D97706] dark:text-[#FBBF24]">{gmailGate.reason}</p>
                )}
                {isDemoMode && (
                  <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                    Demo simulation — no real email will be sent.
                  </p>
                )}
                <div className="grid grid-cols-1 gap-2.5">
                  <input
                    type="text"
                    value={emailSubject}
                    onChange={(e) => setEmailSubject(e.target.value)}
                    placeholder="Email subject"
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                  <textarea
                    rows={2}
                    value={emailCustomMessage}
                    onChange={(e) => setEmailCustomMessage(e.target.value)}
                    placeholder="Optional personalized note for the client..."
                    className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                  <div>
                    <button
                      type="button"
                      onClick={handlePrepareSendEmail}
                      disabled={
                        isPreparingConfirm ||
                        !emailSubject.trim() ||
                        (!isDemoMode && !gmailGate.allowed)
                      }
                      title={!isDemoMode && !gmailGate.allowed ? (gmailGate.reason ?? undefined) : undefined}
                      className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50"
                    >
                      <Mail className="w-3.5 h-3.5" />
                      {isDemoMode ? 'Review & Simulate Send' : 'Review & Send Email'}
                    </button>
                  </div>
                </div>
              </div>

              {/* Optional kickoff call booking */}
              <div className="space-y-3 border-t border-[#E2E8F0] dark:border-[#273449] pt-4">
                <div className="flex items-center gap-2">
                  <Calendar className="w-4 h-4 text-[#3B82F6] dark:text-[#60A5FA]" />
                  <h3 className="text-xs font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                    {isDemoMode ? 'Book Kickoff Call (demo simulation)' : 'Book Kickoff Call (Confirmation Required)'}
                  </h3>
                </div>
                {!isDemoMode && !calendarGate.allowed && (
                  <p className="text-xs text-[#D97706] dark:text-[#FBBF24]">{calendarGate.reason}</p>
                )}
                {isDemoMode && (
                  <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
                    Demo simulation — no real calendar event will be created.
                  </p>
                )}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  <input
                    type="date"
                    value={bookingDate}
                    onChange={(e) => setBookingDate(e.target.value)}
                    className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                  <input
                    type="time"
                    value={bookingTime}
                    onChange={(e) => setBookingTime(e.target.value)}
                    className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm font-mono text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                  <select
                    value={bookingDurationHrs}
                    onChange={(e) => setBookingDurationHrs(Number(e.target.value))}
                    className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  >
                    <option value={0.5}>30 minutes</option>
                    <option value={1}>1 hour</option>
                    <option value={1.5}>1.5 hours</option>
                    <option value={2}>2 hours</option>
                  </select>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <input
                    type="text"
                    value={bookingMeetingType}
                    onChange={(e) => setBookingMeetingType(e.target.value)}
                    placeholder="Meeting type"
                    className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                  <input
                    type="text"
                    value={bookingTimezone}
                    onChange={(e) => setBookingTimezone(e.target.value)}
                    placeholder="Timezone"
                    className="rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                  />
                </div>
                <input
                  type="text"
                  value={bookingNotes}
                  onChange={(e) => setBookingNotes(e.target.value)}
                  placeholder="Optional agenda or calendar notes..."
                  className="w-full rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-[#F8FAFC] dark:bg-[#0B1120] px-3 py-1.5 text-sm text-[#0F172A] dark:text-[#F8FAFC]"
                />
                <label className="inline-flex items-center gap-2 text-xs text-[#64748B] dark:text-[#94A3B8]">
                  <input
                    type="checkbox"
                    checked={bookingDepositPaid}
                    onChange={(e) => setBookingDepositPaid(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Deposit already received
                </label>
                {slotStatus && (
                  <p
                    className={`text-xs ${
                      slotStatus.available
                        ? 'text-[#16A34A] dark:text-[#4ADE80]'
                        : 'text-[#DC2626] dark:text-[#F87171]'
                    }`}
                  >
                    {slotStatus.message}
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={handleCheckAvailability}
                    disabled={checkingSlot}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#0B1120] px-3 py-1.5 text-xs font-medium text-[#0F172A] dark:text-[#F8FAFC] hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
                  >
                    {checkingSlot && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    Check Availability
                  </button>
                  <button
                    type="button"
                    onClick={handlePrepareBooking}
                    disabled={isPreparingConfirm || (!isDemoMode && !calendarGate.allowed)}
                    title={!isDemoMode && !calendarGate.allowed ? (calendarGate.reason ?? undefined) : undefined}
                    className="inline-flex items-center gap-1.5 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50"
                  >
                    <Calendar className="w-3.5 h-3.5" />
                    {isDemoMode ? 'Review & Simulate Booking' : 'Review & Book Slot'}
                  </button>
                </div>
              </div>
            </section>
          )}
        </div>

        {/* Right column: Sticky deterministic quote summary */}
        <aside className="xl:col-span-5 xl:sticky xl:top-20 rounded-lg border border-[#E2E8F0] dark:border-[#273449] bg-white dark:bg-[#172033] p-5 space-y-5">
          <div>
            <h2 className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              Calculation Summary
            </h2>
            <p className="mt-0.5 text-xs text-[#64748B] dark:text-[#94A3B8]">
              {isDemoMode
                ? 'Preview calculated from the sample rate card in this demo session.'
                : 'Deterministic preview — recalculated and verified server-side before saving.'}
            </p>
          </div>

          {calculation && selectedService ? (
            <>
              <dl className="divide-y divide-[#E2E8F0] dark:divide-[#273449] text-sm">
                <div className="flex justify-between py-2.5">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Base Rate</dt>
                  <dd className="font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                    {formatCurrency(calculation.result.base_rate_usd)} / {selectedService.unit}
                  </dd>
                </div>
                <div className="flex justify-between py-2.5">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">
                    Base Amount ({calculation.result.units} {calculation.result.units === 1 ? 'unit' : 'units'})
                  </dt>
                  <dd className="font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                    {formatCurrency(calculation.result.base_amount_usd)}
                  </dd>
                </div>
                <div className="flex justify-between py-2.5">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Market Adjustment</dt>
                  <dd className="font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                    {calculation.result.market_adj_usd >= 0 ? '+' : ''}
                    {formatCurrency(calculation.result.market_adj_usd)}
                  </dd>
                </div>
                <div className="flex justify-between py-2.5">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">
                    Discount ({calculation.result.discount_pct}%)
                  </dt>
                  <dd className="font-mono tabular-nums text-[#DC2626] dark:text-[#F87171]">
                    -{formatCurrency(calculation.result.discount_amt_usd)}
                  </dd>
                </div>
                <div className="flex justify-between py-2.5">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">Subtotal</dt>
                  <dd className="font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                    {formatCurrency(calculation.result.subtotal_usd)}
                  </dd>
                </div>
                <div className="flex justify-between py-2.5">
                  <dt className="text-[#64748B] dark:text-[#94A3B8]">
                    Tax ({calculation.result.tax_rate_pct}%)
                  </dt>
                  <dd className="font-mono tabular-nums text-[#0F172A] dark:text-[#F8FAFC]">
                    {formatCurrency(calculation.result.tax_usd)}
                  </dd>
                </div>
                <div className="flex justify-between pt-3 pb-1 text-base font-semibold">
                  <dt className="text-[#0F172A] dark:text-[#F8FAFC]">Total (USD)</dt>
                  <dd className="font-mono tabular-nums text-[#172554] dark:text-[#60A5FA]">
                    {formatCurrency(calculation.result.total_usd)}
                  </dd>
                </div>
              </dl>

              {!calculation.valid && calculation.error && (
                <div className="rounded-md border border-red-200 dark:border-red-900/50 bg-red-50/70 dark:bg-red-950/20 px-3 py-2 text-xs text-[#DC2626] dark:text-[#F87171]">
                  {calculation.error}
                </div>
              )}

              <button
                type="button"
                onClick={handleSaveQuote}
                disabled={isSavingQuote || !calculation.valid}
                className="w-full inline-flex items-center justify-center gap-2 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2.5 text-sm font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50 transition-colors"
              >
                {isSavingQuote ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Save className="w-4 h-4" />
                )}
                {isSavingQuote
                  ? 'Saving Quote…'
                  : isDemoMode
                    ? dispatchToN8n
                      ? 'Save Draft & Simulate Sync (demo)'
                      : 'Save Draft in Demo Session'
                    : dispatchToN8n
                      ? 'Save Draft & Sync to Sheets'
                      : 'Save Draft Locally'}
              </button>
            </>
          ) : (
            <p className="text-xs text-[#64748B] dark:text-[#94A3B8]">
              Select a service to calculate a quote.
            </p>
          )}
        </aside>
      </div>

      {/* Mobile/tablet sticky total bar: total + save stay visible while
          the form scrolls (summary card is below the form under xl). */}
      {calculation && selectedService && (
        <div className="fixed bottom-0 inset-x-0 z-40 xl:hidden border-t border-[#E2E8F0] dark:border-[#273449] bg-white/95 dark:bg-[#172033]/95 backdrop-blur-sm px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
          <div className="flex items-center justify-between gap-3 max-w-[1440px] mx-auto">
            <div className="min-w-0">
              <p className="text-[11px] font-medium text-[#64748B] dark:text-[#94A3B8]">Total (USD)</p>
              <p className="font-mono tabular-nums text-lg font-semibold leading-tight text-[#172554] dark:text-[#60A5FA]">
                {formatCurrency(calculation.result.total_usd)}
              </p>
            </div>
            <button
              type="button"
              onClick={handleSaveQuote}
              disabled={isSavingQuote || !calculation.valid}
              className="inline-flex items-center justify-center gap-2 rounded-md bg-[#172554] dark:bg-[#3B82F6] px-4 py-2.5 text-sm font-medium text-white hover:bg-[#1e3a8a] dark:hover:bg-[#2563EB] disabled:opacity-50 transition-colors shrink-0"
            >
              {isSavingQuote ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              {isSavingQuote ? 'Saving Quote…' : isDemoMode ? 'Save Draft (demo)' : 'Save Draft'}
            </button>
          </div>
        </div>
      )}

      {/* Confirmation modal for email & calendar */}
      <ConfirmModal
        open={Boolean(pendingAction)}
        title={
          pendingAction?.kind === 'send_email'
            ? 'Confirm Quote Email Dispatch'
            : 'Confirm Calendar Booking'
        }
        description={
          pendingAction?.kind === 'send_email'
            ? 'Step 2 of 2: Enter the approval code to send this email through Gmail.'
            : 'Confirm to create this Google Calendar event.'
        }
        details={pendingAction?.details || []}
        verificationCode={
          pendingAction?.kind === 'send_email' ? pendingAction.verificationCode : undefined
        }
        verificationInput={verificationCodeInput}
        onVerificationInputChange={(val) => {
          setVerificationCodeInput(val);
          if (verificationError) setVerificationError(null);
        }}
        verificationError={verificationError}
        warningNote={
          pendingAction?.kind === 'send_email'
            ? 'No email is sent until the 6-digit code is confirmed. The quote only advances to Sent after Gmail confirms delivery.'
            : 'The booking is only confirmed after Google Calendar confirms the event was created.'
        }
        confirmLabel={
          pendingAction?.kind === 'send_email' ? 'Confirm & Send' : 'Confirm & Book Slot'
        }
        isSubmitting={isExecutingConfirm}
        onCancel={() => {
          setPendingAction(null);
          setVerificationCodeInput('');
          setVerificationError(null);
        }}
        onConfirm={handleExecuteConfirm}
      />
    </div>
  );
}
