import { useState, useEffect } from "react";
import styles from "./app-layout.module.css";

export default function AppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [theme, setTheme] = useState<"light" | "dark">("light");

  useEffect(() => {
    const stored = localStorage.getItem("po-theme");
    if (
      stored === "dark" ||
      (stored === null && window.matchMedia("(prefers-color-scheme: dark)").matches)
    ) {
      setTheme("dark");
      document.documentElement.setAttribute("data-theme", "dark");
    }
  }, []);

  return (
    <div className={styles.appLayout}>
      <nav className={styles.topBar}>
        <div className={styles.topBarLeft}>
          <button
            className={styles.sidebarToggle}
            onClick={() => setSidebarOpen(!sidebarOpen)}
            aria-label="Toggle sidebar"
          >
            ☰
          </button>
          <a href="/" className={styles.brand}>
            ◆ Orchestra
          </a>
        </div>
        <div className={styles.topBarCenter}>
          <button
            className={styles.commandPaletteBtn}
            onClick={() => setCommandPaletteOpen(!commandPaletteOpen)}
            aria-label="Command palette"
          >
            ⌘K
          </button>
        </div>
        <div className={styles.topBarRight}>
          <a href="/signin" className="btn btn-primary">
            Sign in
          </a>
          <a href="/" className="btn btn-outline">
            Get started
          </a>
        </div>
      </nav>

      <aside
        className={`${styles.sidebar} ${sidebarOpen ? styles.open : styles.closed}`}
        aria-label="Main navigation"
      >
        <nav className={styles.sidebarNav}>
          <h2 className={styles.sidebarSection}>Workspace</h2>
          <ul>
            <li>
              <a href="/dashboard" className={styles.navLink}>
                Dashboard
              </a>
            </li>
            <li>
              <a href="/runs/new" className={styles.navLink}>
                New run
              </a>
            </li>
            <li>
              <a href="/runs" className={styles.navLink}>
                Runs
              </a>
            </li>
            <li>
              <a href="/papers" className={styles.navLink}>
                Papers
              </a>
            </li>
          </ul>
          <h2 className={styles.sidebarSection}>Resources</h2>
          <ul>
            <li>
              <a href="/templates" className={styles.navLink}>
                Templates
              </a>
            </li>
            <li>
              <a href="/docs" className={styles.navLink}>
                Docs
              </a>
            </li>
          </ul>
          <h2 className={styles.sidebarSection}>Account</h2>
          <ul>
            <li>
              <a href="/account" className={styles.navLink}>
                Profile
              </a>
            </li>
            <li>
              <a href="/account/billing" className={styles.navLink}>
                Billing
              </a>
            </li>
            <li>
              <a href="/account/byok" className={styles.navLink}>
                API keys
              </a>
            </li>
            <li>
              <a href="/account/sessions" className={styles.navLink}>
                Sessions
              </a>
            </li>
          </ul>
        </nav>
      </aside>

      <main className={styles.mainContent}>
        {children}
      </main>

      {sidebarOpen && (
        <div
          className={styles.sidebarOverlay}
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {commandPaletteOpen && (
        <div className={styles.commandPalette}>
          <input
            type="text"
            placeholder="Search runs, pages, commands…"
            className={styles.commandPaletteInput}
            autoFocus
          />
          <div className={styles.commandPaletteResults}>
            <div className={styles.commandResult}>
              <span>⌘</span> K — Open command palette
            </div>
            <div className={styles.commandResult}>
              <span>G</span> — Go to runs
            </div>
            <div className={styles.commandResult}>
              <span>N</span> — New run
            </div>
            <div className={styles.commandResult}>
              <span>B</span> — Go to billing
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
