import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import ErrorBoundary from './components/ErrorBoundary';
import ProtectedRoute from './components/Auth/ProtectedRoute';
import AdminRoute from './components/Auth/AdminRoute';
import Login from './components/Auth/Login';
import Signup from './components/Auth/Signup';
import VerifyEmail from './components/Auth/VerifyEmail';
import ForgotPassword from './components/Auth/ForgotPassword';
import ResetPassword from './components/Auth/ResetPassword';
import DataLensWorkspace from './components/Workspace/DataLensWorkspace';
import SettingsPage from './components/Settings/SettingsPage';
import AdminDashboard from './components/Admin/AdminDashboard';

export default function App() {
  return (
    <ErrorBoundary
      title="Application Error"
      fallbackMessage="DataLens encountered an unexpected rendering error. You can retry or reload the page without losing your saved workspace data."
      isRoot
    >
      <BrowserRouter>
        <Routes>
        {/* Public Authentication Routes */}
        <Route path="/login" element={<Login />} />
        <Route path="/signup" element={<Signup />} />
        <Route path="/verify-email" element={<VerifyEmail />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword />} />

        {/* Protected DataLens Workspace */}
        <Route
          path="/app"
          element={
            <ProtectedRoute>
              <DataLensWorkspace />
            </ProtectedRoute>
          }
        />

        {/* Protected Reports & Report Builder (WP 5.3) */}
        <Route
          path="/reports"
          element={
            <ProtectedRoute>
              <DataLensWorkspace initialTab="reports" />
            </ProtectedRoute>
          }
        />
        <Route
          path="/reports/:reportId"
          element={
            <ProtectedRoute>
              <DataLensWorkspace initialTab="reports" />
            </ProtectedRoute>
          }
        />

        {/* Protected User Settings (WP 4.5) */}
        <Route
          path="/settings"
          element={
            <ProtectedRoute>
              <SettingsPage />
            </ProtectedRoute>
          }
        />

        {/* Role-Guarded Platform Admin Portal (WP 4.6) */}
        <Route
          path="/admin"
          element={
            <AdminRoute>
              <AdminDashboard />
            </AdminRoute>
          }
        />

        {/* Root and Fallback redirects to /app */}
        <Route path="/" element={<Navigate to="/app" replace />} />
        <Route path="*" element={<Navigate to="/app" replace />} />
      </Routes>
      </BrowserRouter>
    </ErrorBoundary>
  );
}
