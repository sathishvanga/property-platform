import { toRentPage } from "@/lib/pages";

export const dynamic = "force-dynamic";

export function GET(request: Request): Promise<Response> {
  return toRentPage(request);
}
