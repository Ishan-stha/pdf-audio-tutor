import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { initAnalytics } from './analytics';
import { getServerConfig } from './api';
import { initVoices } from './player/engine';
import { preferNeuralVoices } from './player/neuralStore';
import { unlockAudioOnFirstTap } from './player/speech';
import { useServer } from './server';
import './index.css';

void initVoices();
unlockAudioOnFirstTap();
initAnalytics();

getServerConfig().then(
  (config) => {
    useServer.setState(config);
    // A public demo has its voices ready, and phone browsers often have no French voice of their own.
    if (config.hosted) preferNeuralVoices();
  },
  () => undefined, // the first real request reports the problem
);

// Some browsers keep speaking after the tab navigates away or reloads.
window.addEventListener('pagehide', () => {
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
});

// Installable app (PWA). Only in production builds: in development the service worker
// would cache Vite's modules and hide changes.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => undefined);
  });
}

const root = document.getElementById('root');
if (!root) throw new Error('Missing #root element');

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
