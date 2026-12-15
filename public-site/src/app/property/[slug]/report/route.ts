import { reportPage, submitReport } from "@/lib/pages";

export const dynamic = "force-dynamic";

type Params = { params: Promise<{ slug: string }> };

export async function GET(request: Request, { params }: Params): Promise<Response> {
  const { slug } = await params;
  return reportPage(request, slug);
}

export async function POST(request: Request, { params }: Params): Promise<Response> {
  const { slug } = await params;
  return submitReport(request, slug);
}
