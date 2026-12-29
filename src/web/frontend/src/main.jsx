import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { MotionConfig } from 'framer-motion';
import App from './App.jsx';
import { AppearanceProvider } from './state/AppearanceProvider';
import { AuthProvider } from './state/AuthProvider';
import { BrainProvider } from './state/BrainProvider';
import { ToastProvider } from './state/ToastProvider';
import { DialogProvider } from './state/DialogProvider';
import { UpdateProvider } from './state/UpdateProvider';
import { VoiceProvider } from './state/VoiceProvider';
import { Backdrop } from './components/atmosphere/Backdrop';
import '@fontsource-variable/bricolage-grotesque/opsz.css';
import '@fontsource-variable/inter/wght.css';
import '@fontsource-variable/jetbrains-mono/wght.css';
import { opened } from './i18n/index.js';
import './index.css';
import { sendFor } from './pages';

// beside the sign-in check, not after it
sendFor(window.location.pathname);

await opened;

createRoot(document.getElementById('root')).render(
    <StrictMode>
        {/* the css media query cannot reach framer's own animations: this does */}
        <MotionConfig reducedMotion="user">
        <AppearanceProvider>
            <ToastProvider>
                <DialogProvider>
                    <Backdrop />
                    {/* nothing under the gate asks the brain for anything until it may */}
                    <AuthProvider>
                        <BrainProvider>
                            <UpdateProvider>
                                <VoiceProvider>
                                    <BrowserRouter>
                                        <App />
                                    </BrowserRouter>
                                </VoiceProvider>
                            </UpdateProvider>
                        </BrainProvider>
                    </AuthProvider>
                </DialogProvider>
            </ToastProvider>
        </AppearanceProvider>
        </MotionConfig>
    </StrictMode>,
);
