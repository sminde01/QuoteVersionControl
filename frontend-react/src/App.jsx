import { useEffect } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import AssembliesView from "./views/AssembliesView.jsx";
import RepoView from "./views/RepoView.jsx";
// import SearchView from "./views/SearchView.jsx"; // disabled for first version
import HowItWorksView from "./views/HowItWorksView.jsx";
import { useAuth } from "./auth.jsx";
import { FolderIcon, HelpIcon } from "./components/Icons.jsx";
import logoUrl from "./assets/logo.png";
import { loadGA, trackEvent } from "./ga.js";

export default function App() {
  const { isEditor } = useAuth();
  const location = useLocation();

  useEffect(() => {
    loadGA("quotevault-v1");
  }, []);

  useEffect(() => {
    trackEvent("page_view", { page_path: location.pathname });
  }, [location.pathname]);

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="logo">
          <div className="mark"><img src={logoUrl} alt="QuoteVault" /></div>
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
          {/* Search parts — disabled for first version
          <NavLink to="/search" className={({ isActive }) => (isActive ? "active" : "")}>
            <SearchIcon /> Search parts
          </NavLink>
          */}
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
          {/* Search parts — disabled for first version
          <Route path="/search" element={<SearchView />} />
          */}
          <Route path="/how" element={<HowItWorksView />} />
        </Routes>
      </main>
    </div>
  );
}
