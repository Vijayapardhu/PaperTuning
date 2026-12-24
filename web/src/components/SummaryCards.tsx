"use client";

type SummaryCardProps = {
  papersFound: number;
  citationsVerified: number;
  sectionsWritten: number;
  checksPassed: number;
  checksTotal: number;
};

const CARD: Array<{
  key: keyof SummaryCardProps;
  title: string;
  subtitle: string;
  icon: string;
}> = [
  {
    key: "papersFound",
    title: "Papers found",
    subtitle: "candidate literature discovered",
    icon: "📄",
  },
  {
    key: "citationsVerified",
    title: "Citations verified",
    subtitle: "references confirmed against sources",
    icon: "🔗",
  },
  {
    key: "sectionsWritten",
    title: "Sections written",
    subtitle: "draft sections composed",
    icon: "✍️",
  },
  {
    key: "checksPassed",
    title: "Checks passed",
    subtitle: "quality gates cleared",
    icon: "✅",
  },
];

export function SummaryCards({
  papersFound,
  citationsVerified,
  sectionsWritten,
  checksPassed,
  checksTotal,
}: SummaryCardProps) {
  const values: { [K in keyof SummaryCardProps]: number } = {
    papersFound,
    citationsVerified,
    sectionsWritten,
    checksPassed,
    checksTotal,
  };

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
        gap: "var(--space-4)",
        marginBottom: "var(--space-6)",
      }}
    >
      {CARD.map((card) => {
        const value = values[card.key];
        const total =
          card.key === "checksPassed" ? ` / ${checksTotal}` : "";
        return (
          <div
            key={card.key}
            style={{
              border: "1px solid var(--border)",
              borderRadius: "var(--radius-md)",
              padding: "var(--space-4) var(--space-6)",
              background: "var(--bg-subtle)",
            }}
          >
            <div style={{ fontSize: "1.75rem", lineHeight: 1 }} aria-hidden="true">
              {card.icon}
            </div>
            <div
              style={{
                fontSize: "var(--text-lg)",
                fontWeight: 700,
                marginTop: "var(--space-2)",
                marginBottom: "var(--space-1)",
              }}
            >
              {value}{total}
            </div>
            <div style={{ fontSize: "var(--text-xs)", color: "var(--text-muted)" }}>
              {card.title}
            </div>
            <div
              style={{
                fontSize: "var(--text-xs)",
                color: "var(--text-subtle)",
                marginTop: "var(--space-1)",
              }}
            >
              {card.subtitle}
            </div>
          </div>
        );
      })}
    </div>
  );
}
