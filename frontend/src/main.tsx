import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { initVoices } from './player/engine';
import './index.css';

void initVoices();

// Some browsers keep speaking after the tab navigates away or reloads.
window.addEventListener('pagehide', () => {
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
});

const root = document.getElementById('root');
if (!root) throw new Error('Missing #root element');

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
