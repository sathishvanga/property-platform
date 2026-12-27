import { useEffect, type ReactElement } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { loginRedirect } from "@/auth/loginRedirect";
import { AgencySettings } from "@/pages/agency/AgencySettings";
import { GetStartedPage } from "@/pages/agency/GetStarted";
import { Join } from "@/pages/agency/Join";
import { StartAgency } from "@/pages/agency/StartAgency";
import { ApplicationDetail } from "@/pages/applications/ApplicationDetail";
import { ApplicationsList } from "@/pages/applications/ApplicationsList";
import { AgreementsPage } from "@/pages/agreements/AgreementsPage";
import { ApplyPage } from "@/pages/apply/ApplyPage";
import { AccessChanged } from "@/pages/AccessChanged";
import { AppLayout } from "@/layout/AppLayout";
import { homePath, operatorHome, roleGroup } from "@/layout/nav";
import { ActivityPage } from "@/pages/activity/ActivityPage";
import { Home } from "@/pages/Home";
import { InspectionDetail } from "@/pages/inspections/InspectionDetail";
import { InspectionNew } from "@/pages/inspections/InspectionNew";
import { InspectionsList } from "@/pages/inspections/InspectionsList";
import { ReportEditor } from "@/pages/inspections/ReportEditor";
import { ReportView } from "@/pages/inspections/ReportView";
import { FinancePage } from "@/pages/rent/FinancePage";
import { ReceiptPage } from "@/pages/rent/ReceiptPage";
import { RentList } from "@/pages/rent/RentList";
import { RentPage } from "@/pages/rent/RentPage";
import { TenantPayments } from "@/pages/rent/TenantPayments";
import { IssueDetail } from "@/pages/issues/IssueDetail";
import { IssueNew } from "@/pages/issues/IssueNew";
import { IssuesList } from "@/pages/issues/IssuesList";
import { ComplaintDetail } from "@/pages/complaints/ComplaintDetail";
import { ComplaintNew } from "@/pages/complaints/ComplaintNew";
import { ComplaintsList } from "@/pages/complaints/ComplaintsList";
import { ConversationPage } from "@/pages/messages/ConversationPage";
import { MessagesList } from "@/pages/messages/MessagesList";
import { MyApplication } from "@/pages/MyApplication";
import { MyApplications } from "@/pages/MyApplications";
import { Accounts } from "@/pages/operator/Accounts";
import { Activity } from "@/pages/operator/Activity";
import { CreateAgency } from "@/pages/operator/CreateAgency";
import { ListingLookup } from "@/pages/operator/ListingLookup";
import { OperatorLayout } from "@/pages/operator/OperatorLayout";
import { OperatorListing } from "@/pages/operator/OperatorListing";
import { Operators } from "@/pages/operator/Operators";
import { Overview } from "@/pages/operator/Overview";
import { ReportsQueue } from "@/pages/operator/ReportsQueue";
import { WorkspacePage } from "@/pages/operator/WorkspacePage";
import { Workspaces } from "@/pages/operator/Workspaces";
import { NotFound } from "@/pages/NotFound";
import { NotificationsPage } from "@/pages/notifications/NotificationsPage";
import { Profile } from "@/pages/Profile";
import { ListingEditor } from "@/pages/listings/ListingEditor";
import { ListingsList } from "@/pages/listings/ListingsList";
import { PeoplePage } from "@/pages/people/PeoplePage";
import { PersonPage } from "@/pages/people/PersonPage";
import { PropertiesList } from "@/pages/properties/PropertiesList";
import { PropertyEdit, PropertyNew } from "@/pages/properties/PropertyForm";
import { PropertyDetail } from "@/pages/properties/PropertyDetail";
import { MyTenancy } from "@/pages/tenancies/MyTenancy";
import { MyViewings } from "@/pages/viewings/MyViewings";
import { ViewingDetail } from "@/pages/viewings/ViewingDetail";
import { ViewingsList } from "@/pages/viewings/ViewingsList";
import { TenanciesList } from "@/pages/tenancies/TenanciesList";
import { TenancyDetail } from "@/pages/tenancies/TenancyDetail";
import { TenancyNew } from "@/pages/tenancies/TenancyNew";
import { Welcome } from "@/pages/Welcome";
import { StartWorkspace } from "@/pages/workspaces/StartWorkspace";
import { Button, EmptyState, Spinner } from "@/ui";

/** A page that needs sign-in but no workspace. Signed out, the person goes to sign-in and comes
 * back to the same page (`to` is one of the paths the API accepts as `return_to`). */
function SignedIn({ to, children }: { to: string; children: ReactElement }) {
  const { me } = useAuth();
  useEffect(() => {
    if (!me) loginRedirect.go(to);
  }, [me, to]);
  return me ? children : <Spinner />;
}

export function AppRoutes() {
  const { me, loading, error, retry } = useAuth();
  if (loading) return <Spinner />;
  if (error && !me) {
    return (
      <div className="mx-auto max-w-md p-6">
        <EmptyState title="We couldn't reach the server" text="Please check your connection and try again." action={<Button onClick={retry}>Retry</Button>} />
      </div>
    );
  }
  // The apply page sits outside the sign-in branches so it works signed out, without memberships,
  // and stays mounted while /me changes after an application is sent. Starting an agency and the
  // invite link are the same: each ends by opening a workspace, which changes /me under the page.
  return (
    <Routes>
      <Route path="/apply/:slug" element={<ApplyPage />} />
      <Route path="/start-agency" element={<SignedIn to="/start-agency"><StartAgency /></SignedIn>} />
      <Route path="/join" element={<SignedIn to="/join"><Join /></SignedIn>} />
      <Route path="*" element={<MainRoutes />} />
    </Routes>
  );
}

/** Where an operator starts: Overview when they may see it, else the first page they may. */
function OperatorHome() {
  const { canOperate } = useAuth();
  const home = operatorHome(canOperate);
  return home === "/operator" ? <Overview /> : <Navigate to={home} replace />;
}

/** The platform operator's console; OperatorLayout answers "not found" to everyone else, and
 * each page to an operator without its permission. */
function operatorRoutes() {
  return (
    <Route path="/operator" element={<OperatorLayout />}>
      <Route index element={<OperatorHome />} />
      <Route path="workspaces" element={<Workspaces />} />
      <Route path="workspaces/new" element={<CreateAgency />} />
      <Route path="workspaces/:workspaceId" element={<WorkspacePage />} />
      <Route path="reports" element={<ReportsQueue />} />
      <Route path="listings" element={<ListingLookup />} />
      <Route path="listings/:slug" element={<OperatorListing />} />
      <Route path="accounts" element={<Accounts />} />
      <Route path="activity" element={<Activity />} />
      <Route path="operators" element={<Operators />} />
    </Route>
  );
}

function MainRoutes() {
  const { me, role, isOperator } = useAuth();
  if (!me) {
    return (
      <Routes>
        <Route path="/start-workspace" element={<SignedIn to="/start-workspace"><Spinner /></SignedIn>} />
        <Route path="*" element={<Welcome />} />
      </Routes>
    );
  }
  if (!me.active_membership_id) {
    // An operator without a membership lands on the console's Overview (spec 9.10).
    return (
      <Routes>
        <Route path="/start-workspace" element={<StartWorkspace />} />
        {operatorRoutes()}
        <Route path="*" element={isOperator ? <Navigate to="/operator" replace /> : <AccessChanged />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/" element={<Navigate to={homePath(roleGroup(role))} replace />} />
      {operatorRoutes()}
      <Route element={<AppLayout />}>
        <Route path="/home" element={<Home />} />
        <Route path="/profile" element={<Profile />} />
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/messages" element={<MessagesList />} />
        <Route path="/messages/:conversationId" element={<ConversationPage />} />
        <Route path="/issues" element={<IssuesList />} />
        <Route path="/support" element={<Navigate to="/issues" replace />} />
        <Route path="/issues/new" element={<IssueNew />} />
        <Route path="/issues/:issueId" element={<IssueDetail />} />
        <Route path="/inspections" element={<InspectionsList />} />
        <Route path="/inspections/new" element={<InspectionNew />} />
        <Route path="/inspections/:inspectionId" element={<InspectionDetail />} />
        <Route path="/inspections/:inspectionId/report" element={<ReportEditor />} />
        <Route path="/inspections/:inspectionId/reports/:version" element={<ReportView />} />
        <Route path="/rent" element={<RentList />} />
        <Route path="/finance" element={<FinancePage />} />
        <Route path="/rent/receipts/:entryId" element={<ReceiptPage />} />
        <Route path="/tenancies/:tenancyId/rent" element={<RentPage />} />
        <Route path="/payments" element={<TenantPayments />} />
        <Route path="/complaints" element={<ComplaintsList />} />
        <Route path="/complaints/new" element={<ComplaintNew />} />
        <Route path="/complaints/:complaintId" element={<ComplaintDetail />} />
        <Route path="/team" element={<Navigate to="/people?tab=team" replace />} />
        <Route path="/properties" element={<PropertiesList />} />
        <Route path="/properties/new" element={<PropertyNew />} />
        <Route path="/properties/:propertyId/edit" element={<PropertyEdit />} />
        <Route path="/properties/:propertyId" element={<PropertyDetail />} />
        <Route path="/listings" element={<ListingsList />} />
        <Route path="/tenancies" element={<TenanciesList />} />
        <Route path="/tenancies/new" element={<TenancyNew />} />
        <Route path="/tenancies/:tenancyId" element={<TenancyDetail />} />
        <Route path="/get-started" element={<GetStartedPage />} />
        <Route path="/settings/agency" element={<AgencySettings />} />
        <Route path="/people" element={<PeoplePage />} />
        <Route path="/people/:userId" element={<PersonPage />} />
        <Route path="/tenancy" element={<MyTenancy />} />
        <Route path="/properties/:propertyId/listing" element={<ListingEditor />} />
        <Route path="/applications" element={<ApplicationsList />} />
        <Route path="/applications/:applicationId" element={<ApplicationDetail />} />
        <Route path="/my-applications" element={<MyApplications />} />
        <Route path="/my-applications/:applicationId" element={<MyApplication />} />
        <Route path="/my-viewings" element={<MyViewings />} />
        <Route path="/viewings" element={<ViewingsList />} />
        <Route path="/viewings/:viewingId" element={<ViewingDetail />} />
        <Route path="/agreements" element={<AgreementsPage />} />
        <Route path="/activity" element={<ActivityPage />} />
        <Route path="/start-workspace" element={<StartWorkspace />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
