import "./globals.css";
import { cookies } from "next/headers";
import { resolveContext } from "../auth/context";

type UserContext = Awaited<ReturnType<typeof resolveContext>> | null;

async function getUserContext(): Promise<UserContext> {
  const cookieStore = await cookies();
  const token = cookieStore.get("po_session")?.value;
  if (!token) return null;
  try {
    const request = new Request("http://localhost:3000/", {
      headers: { cookie: `po_session=${token}` },
    });
    return await resolveContext(request);
  } catch {
    return null;
  }
}

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <Body>{children}</Body>
      </body>
    </html>
  );
}

async function Body({
  children,
}: {
  children: React.ReactNode;
}) {
  const ctx = await getUserContext();

  if (ctx) {
    return <AppLayout ctx={ctx}>{children}</AppLayout>;
  }

  return <MarketingLayout>{children}</MarketingLayout>;
}

const commonStyles = {
  appWrapper: {
    display: "flex",
    flexDirection: "column" as const,
    height: "100vh",
    background: "var(--bg)",
  } as React.CSSProperties,
  topBar: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    height: 56,
    padding: "0 var(--space-4)",
    borderBottom: "1px solid var(--border)",
    background: "var(--bg)",
    position: "sticky",
    top: 0,
    zIndex: 100,
  } as React.CSSProperties,
  topBarLeft: {
    display: "flex",
    alignItems: "center",
    gap: "var(--space-4)",
  } as React.CSSProperties,
  sidebarToggle: {
    display: "none",
    background: "none",
    border: "none",
    fontSize: "1.5rem",
    cursor: "pointer",
    color: "var(--text-muted)",
  } as React.CSSProperties,
  brand: {
    fontWeight: 700,
    fontSize: "var(--text-lg)",
    letterSpacing: "-0.02em",
    color: "var(--text)",
    textDecoration: "none",
  } as React.CSSProperties,
  topBarCenter: {
    display: "flex",
    alignItems: "center",
    gap: "var(--space-4)",
    flex: 1,
    maxWidth: 400,
  } as React.CSSProperties,
  commandPaletteBtn: {
    background: "var(--bg-subtle)",
    border: "1px solid var(--border)",
    borderRadius: "var(--radius-md)",
    padding: "var(--space-1) var(--space-3)",
    fontSize: "var(--text-sm)",
    color: "var(--text-muted)",
    cursor: "pointer",
  } as React.CSSProperties,
  topBarRight: {
    display: "flex",
    alignItems: "center",
    gap: "var(--space-3)",
  } as React.CSSProperties,
  sidebar: {
    position: "fixed",
    top: 56,
    left: 0,
    width: 240,
    height: "calc(100vh - 56px)",
    borderRight: "1px solid var(--border)",
    background: "var(--bg)",
    zIndex: 50,
  } as React.CSSProperties,
  sidebarNav: {
    padding: "var(--space-4)",
  } as React.CSSProperties,
  sidebarSection: {
    fontSize: "var(--text-xs)",
    fontWeight: 600,
    textTransform: "uppercase",
    letterSpacing: "0.05em",
    color: "var(--text-subtle)",
    margin: "var(--space-4) 0 var(--space-2)",
  } as React.CSSProperties,
  sidebarList: {
    listStyle: "none",
    padding: 0,
    margin: 0,
  } as React.CSSProperties,
  sidebarItem: {
    marginBottom: "var(--space-1)",
  } as React.CSSProperties,
  navLink: {
    display: "flex",
    alignItems: "center",
    gap: "var(--space-3)",
    padding: "var(--space-2) var(--space-3)",
    borderRadius: "var(--radius-md)",
    color: "var(--text-muted)",
    textDecoration: "none",
    fontSize: "var(--text-sm)",
  } as React.CSSProperties,
  mainContent: {
    marginLeft: 240,
    minHeight: "calc(100vh - 56px)",
    padding: "var(--space-6)",
  } as React.CSSProperties,
};

function AppLayout({
  ctx,
  children,
}: {
  ctx: UserContext;
  children: React.ReactNode;
}) {
  const admin = ctx?.role === "admin";
  return (
    <div style={commonStyles.appWrapper}>
      <nav style={commonStyles.topBar}>
        <div style={commonStyles.topBarLeft}>
          <button
            className="sidebarToggle"
            style={commonStyles.sidebarToggle}
            aria-label="Toggle sidebar"
          >
            ☰
          </button>
          <a href="/" style={commonStyles.brand}>
            ◆ Orchestra
          </a>
        </div>
        <div style={commonStyles.topBarCenter}>
          <button
            className="commandPaletteBtn"
            style={commonStyles.commandPaletteBtn}
            aria-label="Command palette"
          >
            ⌘K
          </button>
        </div>
        <div style={commonStyles.topBarRight}>
          <CreditMeter ctx={ctx} />
          <UserMenu ctx={ctx} />
          <a
            href="/account"
            style={{
              ...commonStyles.navLink,
              padding: "var(--space-1) var(--space-3)",
              fontSize: "var(--text-sm)",
            }}
          >
            Account
          </a>
        </div>
      </nav>

      <aside style={commonStyles.sidebar} aria-label="Main navigation">
        <nav style={commonStyles.sidebarNav}>
          <h2 style={commonStyles.sidebarSection}>Workspace</h2>
          <ul style={commonStyles.sidebarList}>
            <li style={commonStyles.sidebarItem}>
              <a href="/dashboard" style={commonStyles.navLink}>
                Dashboard
              </a>
            </li>
            <li style={commonStyles.sidebarItem}>
              <a href="/runs/new" style={commonStyles.navLink}>
                New run
              </a>
            </li>
            <li style={commonStyles.sidebarItem}>
              <a href="/runs" style={commonStyles.navLink}>
                Runs
              </a>
            </li>
            <li style={commonStyles.sidebarItem}>
              <a href="/papers" style={commonStyles.navLink}>
                Papers
              </a>
            </li>
          </ul>
          <h2 style={commonStyles.sidebarSection}>Resources</h2>
          <ul style={commonStyles.sidebarList}>
            <li style={commonStyles.sidebarItem}>
              <a href="/templates" style={commonStyles.navLink}>
                Templates
              </a>
            </li>
            <li style={commonStyles.sidebarItem}>
              <a href="/docs" style={commonStyles.navLink}>
                Docs
              </a>
            </li>
          </ul>
          <h2 style={commonStyles.sidebarSection}>Account</h2>
          <ul style={commonStyles.sidebarList}>
            <li style={commonStyles.sidebarItem}>
              <a href="/account" style={commonStyles.navLink}>
                Profile
              </a>
            </li>
            <li style={commonStyles.sidebarItem}>
              <a href="/account/billing" style={commonStyles.navLink}>
                Billing
              </a>
            </li>
            <li style={commonStyles.sidebarItem}>
              <a href="/account/byok" style={commonStyles.navLink}>
                API keys
              </a>
            </li>
            <li style={commonStyles.sidebarItem}>
              <a href="/account/sessions" style={commonStyles.navLink}>
                Sessions
              </a>
            </li>
          </ul>
          {admin && (
            <>
              <h2 style={commonStyles.sidebarSection}>Admin</h2>
              <ul style={commonStyles.sidebarList}>
                <li style={commonStyles.sidebarItem}>
                  <a href="/admin" style={commonStyles.navLink}>
                    Overview
                  </a>
                </li>
                <li style={commonStyles.sidebarItem}>
                  <a href="/admin/providers" style={commonStyles.navLink}>
                    Providers
                  </a>
                </li>
                <li style={commonStyles.sidebarItem}>
                  <a href="/admin/templates" style={commonStyles.navLink}>
                    Templates
                  </a>
                </li>
                <li style={commonStyles.sidebarItem}>
                  <a href="/admin/users" style={commonStyles.navLink}>
                    Users
                  </a>
                </li>
                <li style={commonStyles.sidebarItem}>
                  <a href="/admin/runs" style={commonStyles.navLink}>
                    Runs
                  </a>
                </li>
                <li style={commonStyles.sidebarItem}>
                  <a href="/admin/plans" style={commonStyles.navLink}>
                    Plans
                  </a>
                </li>
                <li style={commonStyles.sidebarItem}>
                  <a href="/admin/audit" style={commonStyles.navLink}>
                    Audit log
                  </a>
                </li>
              </ul>
            </>
          )}
        </nav>
      </aside>

      <main style={commonStyles.mainContent}>{children}</main>
    </div>
  );
}

function CreditMeter({ ctx }: { ctx: UserContext }) {
  const monthlyRuns = (ctx?.entitlements as any)?.monthlyRuns ?? 0;
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-2)",
        fontSize: "var(--text-xs)",
        color: "var(--text-muted)",
      }}
    >
      <span
        style={{
          fontWeight: 600,
          color: "var(--text)",
        }}
      >
        {ctx?.plan}
      </span>
      <div
        style={{
          width: 60,
          height: 6,
          background: "var(--bg-subtle)",
          borderRadius: "var(--radius-sm)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            height: "100%",
            background: "var(--accent)",
            transition: "width var(--dur-base) var(--ease)",
            width: "50%",
          }}
        />
      </div>
      <a
        href="/account/billing"
        style={{
          fontSize: "var(--text-xs)",
          color: "var(--accent)",
          textDecoration: "none",
        }}
      >
        Upgrade
      </a>
    </div>
  );
}

function UserMenu({ ctx }: { ctx: UserContext }) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-2)",
        fontSize: "var(--text-xs)",
        color: "var(--text-muted)",
      }}
    >
      <span
        style={{
          color: "var(--text)",
          fontWeight: 500,
        }}
      >
        {ctx?.userId?.slice(0, 8)}…
      </span>
      {ctx?.role === "admin" && (
        <span
          style={{
            background: "var(--bg-subtle)",
            border: "1px solid var(--border)",
            borderRadius: "var(--radius-sm)",
            padding: "1px 6px",
            fontSize: "var(--text-xs)",
          }}
        >
          admin
        </span>
      )}
    </div>
  );
}

function MarketingLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column" as const,
        minHeight: "100vh",
        background: "var(--bg)",
      }}
    >
      <nav
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "var(--space-3) var(--space-4)",
          borderBottom: "1px solid var(--border)",
          background: "var(--bg)",
        }}
      >
        <div
          style={{
            fontWeight: 700,
            fontSize: "var(--text-lg)",
            letterSpacing: "-0.02em",
            color: "var(--text)",
            textDecoration: "none",
          }}
        >
          Paper Orchestra
        </div>
        <div
          style={{
            display: "flex",
            gap: "var(--space-4)",
            alignItems: "center",
          }}
        >
          <a
            href="/"
            style={{
              fontSize: "var(--text-sm)",
              color: "var(--text-muted)",
              textDecoration: "none",
            }}
          >
            Home
          </a>
          <a
            href="/pricing"
            style={{
              fontSize: "var(--text-sm)",
              color: "var(--text-muted)",
              textDecoration: "none",
            }}
          >
            Pricing
          </a>
          <a href="/docs" style={{ fontSize: "var(--text-sm)", color: "var(--text-muted)", textDecoration: "none" }}>
            Docs
          </a>
          <a
            href="/signin"
            style={{
              ...commonStyles.navLink,
              padding: "var(--space-1) var(--space-3)",
              fontSize: "var(--text-sm)",
            }}
          >
            Sign in
          </a>
        </div>
      </nav>
      <main>{children}</main>
      <footer
        style={{
          marginTop: "auto",
          padding: "var(--space-8) var(--space-4)",
          borderTop: "1px solid var(--border)",
        }}
      >
        <div
          style={{
            display: "flex",
            gap: "var(--space-6)",
            marginBottom: "var(--space-3)",
          }}
        >
          <a
            href="/legal/terms"
            style={{
              color: "var(--text-muted)",
              fontSize: "var(--text-xs)",
              textDecoration: "none",
            }}
          >
            Terms
          </a>
          <a
            href="/legal/privacy"
            style={{
              color: "var(--text-muted)",
              fontSize: "var(--text-xs)",
              textDecoration: "none",
            }}
          >
            Privacy
          </a>
          <a
            href="/legal/ai-disclosure"
            style={{
              color: "var(--text-muted)",
              fontSize: "var(--text-xs)",
              textDecoration: "none",
            }}
          >
            AI-use disclosure
          </a>
        </div>
        <p
          style={{
            color: "var(--text-muted)",
            fontSize: "var(--text-xs)",
          }}
        >
          © 2026 Paper Orchestra. All rights reserved.
        </p>
      </footer>
    </div>
  );
}
