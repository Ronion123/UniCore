import { Navigate, Route, Routes } from 'react-router-dom';
import AppShell from './layouts/AppShell';
import OverviewPage from './pages/OverviewPage';
import InstancesPage from './pages/InstancesPage';
import InstanceDetailPage from './pages/InstanceDetailPage';
import TemplatesPage from './pages/TemplatesPage';
import ImagesPage from './pages/ImagesPage';
import RegistriesPage from './pages/RegistriesPage';
import ProfilesPage from './pages/ProfilesPage';
import PlatformsPage from './pages/PlatformsPage';
import NodesPage from './pages/NodesPage';
import EventsPage from './pages/EventsPage';
import DocsPage from './pages/DocsPage';
import DocsManagePage from './pages/DocsManagePage';
import ImageBuildsPage from './pages/ImageBuildsPage';

export default function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/instances" element={<InstancesPage />} />
        <Route path="/instances/:sessionNo/:instanceNo" element={<InstanceDetailPage />} />
        <Route path="/templates" element={<TemplatesPage />} />
        <Route path="/images" element={<ImagesPage />} />
        <Route path="/image-builds" element={<ImageBuildsPage />} />
        <Route path="/registries" element={<RegistriesPage />} />
        <Route path="/profiles" element={<ProfilesPage />} />
        <Route path="/platforms" element={<PlatformsPage />} />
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
