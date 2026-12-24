import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from './context/ThemeContext';
import { ToastProvider } from './context/ToastContext';
import { DemoProvider } from './context/DemoContext';
import { AssistantProvider } from './context/AssistantContext';
import { AppShell } from './components/layout/AppShell';
import { Dashboard } from './pages/Dashboard';
import { Services } from './pages/Services';
import { QuoteBuilder } from './pages/QuoteBuilder';
import { Clients } from './pages/Clients';
import { Quotes } from './pages/Quotes';
import { Bookings } from './pages/Bookings';
import { Assistant } from './pages/Assistant';
import { Integrations } from './pages/Integrations';
import { Settings } from './pages/Settings';
import { AuthProvider } from './context/AuthContext';
import { LoginPage, RegisterPage, VerifyEmailPage } from './pages/AuthPages';
import { AdminPage } from './pages/Admin';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
          <DemoProvider>
            <AssistantProvider>
              <BrowserRouter>
                <Routes>
                  <Route path="/login" element={<LoginPage />} />
                  <Route path="/register" element={<RegisterPage />} />
                  <Route path="/admin/login" element={<LoginPage admin />} />
                  <Route path="/verify-email" element={<VerifyEmailPage />} />
                  <Route path="/admin" element={<AdminPage />} />
                  <Route element={<AppShell />}>
                    <Route path="/" element={<Dashboard />} />
                    <Route path="/services" element={<Services />} />
                    <Route path="/quote-builder" element={<QuoteBuilder />} />
                    <Route path="/clients" element={<Clients />} />
                    <Route path="/quotes" element={<Quotes />} />
                    <Route path="/bookings" element={<Bookings />} />
                    <Route path="/assistant" element={<Assistant />} />
                    <Route path="/integrations" element={<Integrations />} />
                    <Route path="/settings" element={<Settings />} />
                    <Route path="*" element={<Navigate to="/" replace />} />
                  </Route>
                </Routes>
              </BrowserRouter>
            </AssistantProvider>
          </DemoProvider>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

export default App;
