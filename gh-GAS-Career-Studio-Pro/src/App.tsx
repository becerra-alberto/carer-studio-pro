/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState, useEffect } from 'react';
import { BrowserRouter, useRoutes, useLocation, Navigate, useSearchParams } from 'react-router-dom';
import { Sidebar } from './components/Sidebar';
import Dashboard from './views/Dashboard';
import Pipeline from './views/Pipeline';
import Atoms from './views/Atoms';
import QualityLab from './views/QualityLab';
import Settings from './views/Settings';
import { AnimatePresence, motion } from 'motion/react';

function Layout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex h-screen bg-white overflow-hidden">
      <Sidebar />
      <main className="flex-1 overflow-auto bg-white relative">
        {children}
      </main>
    </div>
  );
}

function AnimatedRoutes() {
  const location = useLocation();
  const element = useRoutes([
    { path: "/", element: <Dashboard /> },
    { path: "/pipeline", element: <Pipeline /> },
    { path: "/atoms", element: <Atoms /> },
    { path: "/quality", element: <QualityLab /> },
    { path: "/settings", element: <Settings /> },
    { path: "*", element: <Navigate to="/" replace /> },
  ]);
  
  if (!element) return null;

  return (
    <AnimatePresence mode="wait">
      {React.cloneElement(element, { key: location.pathname })}
    </AnimatePresence>
  );
}

function AppContent() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [resetKey, setResetKey] = useState(0);

  useEffect(() => {
    // Ensure initial state is always available
    if (!window.__appState) {
      window.__appState = {
        selectedModel: 'claude-sonnet-4-6',
        extendedThinking: false,
        selectedApplicationId: 'app-1',
        gateAState: 'locked',
        gateBState: 'locked',
        gateCState: 'locked',
        statusBadge: 'captured',
        pendingCount: 3,
      };
    }

    if (searchParams.get('reset') === 'true') {
      setResetKey(k => k + 1);
      searchParams.delete('reset');
      setSearchParams(searchParams, { replace: true });
      
      // Reset global state snapshot
      window.__appState = {
        selectedModel: 'claude-sonnet-4-6',
        extendedThinking: false,
        selectedApplicationId: 'app-1',
        gateAState: 'locked',
        gateBState: 'locked',
        gateCState: 'locked',
        statusBadge: 'captured',
        pendingCount: 3,
      };
      
      // Also dispatch a global event just in case any component needs it
      window.dispatchEvent(new CustomEvent('RESET_ALL'));
    }
  }, [searchParams, setSearchParams]);

  return (
    <React.Fragment key={resetKey}>
      <Layout>
        <AnimatedRoutes />
      </Layout>
    </React.Fragment>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppContent />
    </BrowserRouter>
  );
}

