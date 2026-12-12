export function Hero({ title, subtitle, items = [] }: { title: string; subtitle?: string; items?: { label: string; value: string }[] }) {
  return (
    <section className="rounded-card bg-navy p-5 text-white">
      <h2 className="text-lg font-bold">{title}</h2>
      {subtitle && <p className="mt-1 text-sm text-white/70">{subtitle}</p>}
      {items.length > 0 && (
        <dl className="mt-4 grid grid-cols-2 gap-3">
          {items.map((i) => (
            <div key={i.label}>
              <dt className="text-xs text-white/60">{i.label}</dt>
              <dd className="text-base font-semibold">{i.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
