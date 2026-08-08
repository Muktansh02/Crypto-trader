export function WidgetCard({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
      <h3 className="text-xs font-medium uppercase tracking-wide text-slate-400 mb-2">{title}</h3>
      <div className="text-sm">{children}</div>
    </div>
  );
}
