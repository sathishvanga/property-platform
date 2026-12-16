import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, isNotFound, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { loginRedirect } from "@/auth/loginRedirect";
import { Icon } from "@/layout/Icon";
import { Button, Card, EmptyState, Spinner, useToast } from "@/ui";
import { ApplyForm } from "./ApplyForm";
import { ListingSummary } from "./ListingSummary";
import { ViewingRequestCard } from "./ViewingRequestCard";

type PublicListingOut = components["schemas"]["PublicListingOut"];
const SLUG = /^[A-Za-z0-9]{12}$/;

export function ApplyPage() {
  const { slug = "" } = useParams();
  const valid = SLUG.test(slug);
  const listing = useQuery({
    queryKey: ["public-listing", slug],
    enabled: valid,
    retry: false,
    queryFn: async () => unwrap(await api.GET("/api/v1/public/listings/{slug}", { params: { path: { slug } } })),
  });
  return (
    <div className="min-h-screen bg-surface/40">
      <header className="bg-navy px-5 py-4 text-white">
        <div className="mx-auto flex max-w-3xl items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary" aria-hidden>
            <Icon name="home" />
          </span>
          <p className="truncate text-sm font-semibold">{listing.data?.agency.name ?? "View or apply for a property"}</p>
        </div>
      </header>
      <main className="mx-auto max-w-3xl space-y-4 px-5 py-6 pb-16">
        {!valid || (listing.isError && isNotFound(listing.error)) ? (
          <EmptyState title="This listing isn't available" text="It may have been let or withdrawn. Ask the landlord or agency for an up-to-date link." />
        ) : listing.isError ? (
          <EmptyState title="Couldn't load this listing" text={errorText(listing.error, "Please try again.")} />
        ) : listing.isPending ? (
          <Spinner />
        ) : (
          <ApplyContent listing={listing.data} slug={slug} />
        )}
      </main>
    </div>
  );
}

function ApplyContent({ listing, slug }: { listing: PublicListingOut; slug: string }) {
  const { me, refresh } = useAuth();
  const [submitted, setSubmitted] = useState(false);
  return (
    <>
      <ListingSummary listing={listing} />
      {listing.accepting_applications && <ViewingRequestCard slug={slug} />}
      {submitted ? (
        <Submitted listing={listing} />
      ) : !listing.accepting_applications ? (
        <Card>
          <p className="text-sm font-semibold text-navy">This property isn't accepting applications at the moment.</p>
        </Card>
      ) : !me ? (
        <Card title="Apply for this property">
          <p className="text-sm text-body">Sign in or create an account to apply. You'll come straight back here afterwards.</p>
          <Button className="mt-3 w-full md:w-auto" onClick={() => loginRedirect.go(`/apply/${slug}`)}>Sign in to apply</Button>
        </Card>
      ) : (
        <ApplyForm
          slug={slug}
          onSubmitted={async () => {
            await refresh();
            setSubmitted(true);
          }}
        />
      )}
    </>
  );
}

function Submitted({ listing }: { listing: PublicListingOut }) {
  const { me, switchMembership } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const open = useMutation({
    mutationFn: async () => {
      const memberships = me?.memberships ?? [];
      const target =
        memberships.find((m) => m.role === "applicant" && m.agency_name === listing.agency.name) ??
        memberships.find((m) => m.role === "applicant");
      if (target && me?.active_membership_id !== target.id) {
        await switchMembership(target.id);
      }
    },
    onSuccess: () => navigate("/my-applications"),
    onError: (e) => toast.show(errorText(e, "Could not open your applications"), "error"),
  });
  return (
    <Card>
      <h2 ref={heading} tabIndex={-1} className="text-lg font-bold text-navy outline-none">Application sent</h2>
      <p className="mt-1 text-sm text-body">{listing.agency.name} will review your application. You can follow its progress in My applications.</p>
      <Button className="mt-3 w-full md:w-auto" loading={open.isPending} onClick={() => open.mutate()}>View my applications</Button>
    </Card>
  );
}
