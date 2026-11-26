import { NavLink, Route, Routes } from "react-router-dom";
import AssembliesView from "./views/AssembliesView.jsx";
import RepoView from "./views/RepoView.jsx";
import SearchView from "./views/SearchView.jsx"; // disabled for first version
import HowItWorksView from "./views/HowItWorksView.jsx";
import { useAuth } from "./auth.jsx";

import { FolderIcon, HelpIcon, PartSearchIcon } from "./components/Icons.jsx";

import PartSearchView from "./views/PartSearchView.jsx";

export default function App() {
  const { isEditor } = useAuth();

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="logo">
          <div className="mark">Q</div>
          <div className="nm">
            QuoteVault
            <small>Quotes Version Control</small>
          </div>
        </div>
        <nav className="nav">
          <div className="sct">Workspace</div>
          <NavLink to="/" end className={({ isActive }) => (isActive ? "active" : "")}>
            <FolderIcon /> Assemblies
          </NavLink>

        {/* Added Part Search link to the navigation menu */}
          <NavLink to="/part_search" className={({ isActive }) => (isActive ? "active" : "")}>
            <PartSearchIcon /> Part Search
          </NavLink>

          <div className="sct">Help</div>
          <NavLink to="/how" className={({ isActive }) => (isActive ? "active" : "")}>
            <HelpIcon /> How it works
          </NavLink>
        </nav>
      </aside>
      <main>
        <Routes>
          <Route path="/" element={<AssembliesView />} />
          <Route path="/repo/:pn" element={<RepoView />} />
          <Route path="/part_search" element={<PartSearchView />} />
          <Route path="/how" element={<HowItWorksView />} />
        </Routes>
      </main>
    </div>
  );
}
