import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import AppShell from './layouts/AppShell';
import BootPage from './pages/BootPage';
import { useLanguage } from './i18n/useLanguage';
import {
    ActivityPage, CompanionPage, ConversationPage, DiscordPage, DreamsPage, HomePage, MaintenancePage, MemoryPage,
    OnboardingPage, PersonPage, PlanPage, SettingsPage, SkillsPage, UsagePage, WelcomePage,
} from './pages';

export default function App() {
    // every screen is under here, so all of them follow the language
    useLanguage();
    return (
        <Routes>
            <Route path="/" element={<BootPage />} />
            <Route path="/welcome" element={<WelcomePage />} />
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
