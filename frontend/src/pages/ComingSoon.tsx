import { EmptyState } from "@/ui";

export function ComingSoon({ title }: { title: string }) {
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-navy">{title}</h1>
      <EmptyState title="Coming soon" text="This part of the platform is being built and will appear here in a future release." />
    </div>
  );
}
