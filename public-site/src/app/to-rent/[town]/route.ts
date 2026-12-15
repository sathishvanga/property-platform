import { searchPage } from "@/lib/pages";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ town: string }> }): Promise<Response> {
  const { town } = await params;
  return searchPage(request, { town });
}
