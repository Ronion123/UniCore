import { Navigate, Route, Routes } from 'react-router-dom';
import AppShell from './layouts/AppShell';
import OverviewPage from './pages/OverviewPage';
import InstancesPage from './pages/InstancesPage';
import InstanceDetailPage from './pages/InstanceDetailPage';
import TemplatesPage from './pages/TemplatesPage';
import ImagesPage from './pages/ImagesPage';
import RegistriesPage from './pages/RegistriesPage';
import ProfilesPage from './pages/ProfilesPage';
import NodesPage from './pages/NodesPage';
import EventsPage from './pages/EventsPage';
import DocsPage from './pages/DocsPage';
import DocsManagePage from './pages/DocsManagePage';
import WorkshopPage from './pages/WorkshopPage';
import ImageManagementPage from './pages/ImageManagementPage';

export default function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/instances" element={<InstancesPage />} />
        <Route path="/instances/:sessionNo/:instanceNo" element={<InstanceDetailPage />} />
        <Route path="/templates" element={<TemplatesPage />} />
        <Route path="/images" element={<Navigate to="/image-management/list" replace />} />
        <Route path="/image-builds" element={<Navigate to="/workshop" replace />} />
        <Route path="/workshop" element={<WorkshopPage />} />
        <Route path="/registries" element={<Navigate to="/image-management/config" replace />} />
        <Route path="/image-management/config" element={<RegistriesPage />} />
        <Route path="/image-management/list" element={<ImageManagementPage />} />
        <Route path="/image-management/registered" element={<ImagesPage />} />
        <Route path="/profiles" element={<ProfilesPage />} />
        <Route path="/nodes" element={<NodesPage />} />
        <Route path="/events" element={<EventsPage />} />
        <Route path="/docs" element={<DocsPage />} />
        <Route path="/docs/manage" element={<DocsManagePage />} />
        <Route path="/docs/:slug" element={<DocsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
