import { useAuth } from "@/auth/AuthProvider";
import { Card, Hero } from "@/ui";

function greeting(date = new Date()): string {
  const h = date.getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function Home() {
  const { me, activeMembership } = useAuth();
  const firstName = me?.user.full_name.split(" ")[0] || "there";
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold text-navy">{greeting()}, {firstName}</h1>
        <p className="text-sm text-body">{activeMembership?.agency_name}</p>
      </div>
      <Hero title="Your dashboard is on its way" subtitle="Properties, agreements, rent and issues arrive in the next releases." />
      <Card title="What you can do now">
        <p className="text-sm text-body">Manage your profile and sign-in security. Agency admins can invite their team, landlords and tenants.</p>
      </Card>
    </div>
  );
}
