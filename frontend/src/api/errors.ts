export type FieldIssue = { loc: (string | number)[]; msg: string };
export type FieldErrors = Record<string, string>;

export type Problem = {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  request_id?: string | null;
  errors?: FieldIssue[];
};

export class ApiError extends Error {
  constructor(public readonly problem: Problem) {
    super(problem.detail || problem.title);
    this.name = "ApiError";
  }
}

function toProblem(error: unknown, response: Response): Problem {
  if (error && typeof error === "object" && "type" in error) {
    const p = error as Partial<Problem>;
    return {
      type: String(p.type),
      title: p.title ?? "Request failed",
      status: p.status ?? response.status,
      detail: p.detail,
      request_id: p.request_id,
      errors: Array.isArray(p.errors) ? p.errors : undefined,
    };
  }
  return { type: "http-error", title: "Request failed", status: response.status };
}

export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || !result.response.ok) {
    throw new ApiError(toProblem(result.error, result.response));
  }
  return result.data as T;
}

export function errorText(error: unknown, fallback: string): string {
  if (!(error instanceof ApiError)) return fallback;
  // A fault on our side carries no words for the person ("Internal error", "Request failed").
  if (error.problem.status >= 500 && !error.problem.detail) return "Something went wrong on our side. Please try again in a moment.";
  return error.message;
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.problem.status === 404;
}

/** A message written by one of the API's own checks arrives as "Value error, Enter a full UK
 * postcode". The prefix is the validator's, not part of the message: it is dropped here, the one
 * place every field message passes, and nothing else about a server message is ever changed. */
export function plainMessage(msg: string): string {
  return msg.replace(/^Value error, /, "");
}

/** Messages for validation issues that point at the whole body, not at one field. */
export function bodyErrors(error: unknown): string[] {
  if (!(error instanceof ApiError) || !error.problem.errors) return [];
  return error.problem.errors
    .filter((issue) => issue.loc.filter((part, i) => !(i === 0 && part === "body")).length === 0)
    .map((issue) => plainMessage(issue.msg));
}

export function fieldErrors(error: unknown): FieldErrors {
  if (!(error instanceof ApiError) || !error.problem.errors) return {};
  const out: FieldErrors = {};
  for (const issue of error.problem.errors) {
    const path = issue.loc.filter((part, i) => !(i === 0 && part === "body")).join(".");
    if (path && !(path in out)) out[path] = plainMessage(issue.msg);
  }
  return out;
}
