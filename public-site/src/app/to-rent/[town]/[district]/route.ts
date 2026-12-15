import { searchPage } from "@/lib/pages";

export const dynamic = "force-dynamic";

export async function GET(
  request: Request,
  { params }: { params: Promise<{ town: string; district: string }> },
): Promise<Response> {
  const { town, district } = await params;
  return searchPage(request, { town, district });
}
