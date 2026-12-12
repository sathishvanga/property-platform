export type Problem = {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  request_id?: string | null;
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
    return { type: String(p.type), title: p.title ?? "Request failed", status: p.status ?? response.status, detail: p.detail, request_id: p.request_id };
  }
  return { type: "http-error", title: "Request failed", status: response.status };
}

export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || !result.response.ok) {
    throw new ApiError(toProblem(result.error, result.response));
  }
  return result.data as T;
}
