import React, { Suspense, lazy } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import AppShell from './layouts/AppShell';
import BootPage from './pages/BootPage';
import { useLanguage } from './i18n/useLanguage';
const WelcomePage = lazy(() => import('./pages/WelcomePage'));
const HomePage = lazy(() => import('./pages/HomePage'));
const CompanionPage = lazy(() => import('./pages/CompanionPage'));
const ConversationPage = lazy(() => import('./pages/ConversationPage'));
const PlanPage = lazy(() => import('./pages/PlanPage'));
const ActivityPage = lazy(() => import('./pages/ActivityPage'));
const UsagePage = lazy(() => import('./pages/UsagePage'));
const MemoryPage = lazy(() => import('./pages/MemoryPage'));
const PersonPage = lazy(() => import('./pages/PersonPage'));
const DreamsPage = lazy(() => import('./pages/DreamsPage'));
const SkillsPage = lazy(() => import('./pages/SkillsPage'));
const DiscordPage = lazy(() => import('./pages/DiscordPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const MaintenancePage = lazy(() => import('./pages/MaintenancePage'));
const OnboardingPage = lazy(() => import('./pages/OnboardingPage'));

export default function App() {
    // every screen is under here, so all of them follow the language
    useLanguage();
    return (
        <Routes>
            <Route path="/" element={<BootPage />} />
            <Route path="/welcome" element={<Suspense fallback={null}><WelcomePage /></Suspense>} />
            <Route path="/dashboard" element={<AppShell />}>
                <Route index element={<HomePage />} />
                <Route path="companion" element={<CompanionPage />} />
                <Route path="conversations/:sessionId" element={<ConversationPage />} />
                <Route path="chat" element={<Navigate to="/dashboard/companion" replace />} />
                <Route path="plan" element={<PlanPage />} />
                <Route path="activity" element={<ActivityPage />} />
                <Route path="usage" element={<UsagePage />} />
                <Route path="memory" element={<MemoryPage />} />
                <Route path="memory/people/:personId" element={<PersonPage />} />
                <Route path="memory/:section" element={<MemoryPage />} />
                <Route path="dreams" element={<DreamsPage />} />
                <Route path="dreams/:dreamId" element={<DreamsPage />} />
                <Route path="skills" element={<SkillsPage />} />
                <Route path="skills/discord" element={<DiscordPage />} />
                <Route path="maintenance" element={<MaintenancePage />} />
                <Route path="onboarding" element={<OnboardingPage />} />
                <Route path="settings" element={<SettingsPage />} />
                <Route path="settings/:section" element={<SettingsPage />} />
            </Route>
            <Route path="*" element={<Navigate to="/dashboard/companion" replace />} />
        </Routes>
    );
}
