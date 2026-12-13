// Temporary types for the sub-project 3 API (overview "Cross-task contract"). The backend adds these
// in S-B1 to S-B3; S-F4 regenerates schema.d.ts and deletes this file. Do not import it outside src/api.
import type { components } from "./schema";

type S = components["schemas"];
type Json<T> = { "application/json": T };
type NoParams = { query?: never; header?: never; path?: never; cookie?: never };
type Headers = { [name: string]: unknown };
type ValidationError = { headers: Headers; content: Json<S["HTTPValidationError"]> };

export type AgencyKind = "agency" | "self_managed";
export type MembershipOut = S["MembershipOut"] & { agency_kind: AgencyKind };
export type NewMembershipOut = S["NewMembershipOut"] & { agency_kind: AgencyKind };
export type MeOut = Omit<S["MeOut"], "memberships" | "new_memberships"> & {
  memberships: MembershipOut[];
  new_memberships: NewMembershipOut[];
};
export type WorkspaceIn = { name: string; public_label: string };
export type WorkspaceOut = { id: string; name: string; kind: AgencyKind; public_label: string };
export type WorkspaceCreatedOut = { workspace: WorkspaceOut; membership_id: string };
export type PropertyAccessMemberOut = { full_name: string; role: "agency_admin" | "agency_staff" };
export type PropertyAccessOut = { agency_name: string; managed_since: string; members: PropertyAccessMemberOut[] };

export interface PendingPaths {
  "/api/v1/workspaces": {
    parameters: NoParams;
    get?: never;
    put?: never;
    post: {
      parameters: NoParams;
      requestBody: { content: Json<WorkspaceIn> };
      responses: { 201: { headers: Headers; content: Json<WorkspaceCreatedOut> }; 422: ValidationError };
    };
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/v1/properties/{property_id}/access": {
    parameters: NoParams;
    get: {
      parameters: { query?: never; header?: never; path: { property_id: string }; cookie?: never };
      requestBody?: never;
      responses: { 200: { headers: Headers; content: Json<PropertyAccessOut> }; 422: ValidationError };
    };
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
}
