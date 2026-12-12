import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export function usePropertyListing(propertyId: string) {
  return useQuery({
    queryKey: ["listings", { property_id: propertyId }],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/listings", { params: { query: { property_id: propertyId } } }));
      return page.items.find((l) => l.status !== "closed") ?? null;
    },
  });
}
