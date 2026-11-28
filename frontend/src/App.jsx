import React, { Suspense, lazy, useEffect } from 'react';
import { AppProvider, useApp } from './state/AppContext';
import Header from './components/layout/Header';
import Footer from './components/layout/Footer';
import ChatPanel from './components/chat/ChatPanel';
import ChatLauncher from './components/chat/ChatLauncher';
import Landing from './pages/Landing';
import Toast from './components/shared/Toast';
import CompareTray from './components/compare/CompareTray';
import { A11yProvider, useA11y } from './a11y/A11yContext';
import AccessibilityPanel from './a11y/AccessibilityPanel';
import ReaderBar from './a11y/ReaderBar';

// Secondary pages are loaded on demand (smaller first load).
const FindLand = lazy(() => import('./pages/FindLand'));
const ZonePage = lazy(() => import('./pages/ZonePage'));
const Advantages = lazy(() => import('./pages/Advantages'));
const Compare = lazy(() => import('./pages/Compare'));
const Services = lazy(() => import('./pages/Services'));
const ChatPage = lazy(() => import('./pages/ChatPage'));
const Agent = lazy(() => import('./pages/Agent'));

function PageFallback() {
  return (
    <div className="container-afi py-16" aria-busy="true">
      <div className="h-10 w-1/3 animate-pulse rounded-xl bg-afi-mist" />
      <div className="mt-6 h-72 animate-pulse rounded-3xl bg-white" />
    </div>
  );
}

// Route names come from src/lib/router.js (paths + redirects of old links).
// Hash routes keep the build a static bundle served without server-side routing.
const PAGES = {
  home: Landing,
  search: FindLand,
  zone: ZonePage,
  advantages: Advantages,
  compare: Compare,
  services: Services,
  chat: ChatPage,
  admin: Agent,
};

function Shell() {
  const { route, chat, closeChat } = useApp();
  const a11y = useA11y();
  const Page = PAGES[route.name] || Landing;
  const onChatPage = route.name === 'chat';

  useEffect(() => {
    if (onChatPage && chat.open) closeChat();
  }, [onChatPage]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    // Mobile only: room at the bottom so the floating Dalila button and the
    // comparison bar never hide the last content of the page.
    <div className="flex min-h-screen flex-col max-md:pb-20">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:start-3 focus:top-3 focus:z-[2000] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:font-bold">
        {a11y.t('skip')}
      </a>
      <Header />
      <main id="main" className="flex-1" key={route.path}>
        <Suspense fallback={<PageFallback />}>
          <Page />
        </Suspense>
      </main>
      <Footer />
      <Toast />
      <CompareTray />
      {/* Accessibility center (opened from the header) and the read-aloud controls. */}
      <AccessibilityPanel />
      <ReaderBar />
      {/* Dalila's floating launcher is on every page; it becomes the chat panel when opened. */}
      {chat.open && !onChatPage ? <ChatPanel variant="drawer" /> : <ChatLauncher />}
    </div>
  );
}

export default function App() {
  return (
    <AppProvider>
      <A11yProvider>
        <Shell />
      </A11yProvider>
    </AppProvider>
  );
}
