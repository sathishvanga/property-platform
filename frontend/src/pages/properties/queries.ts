import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";

export function usePropertyQuery(propertyId: string) {
  return useQuery({
    queryKey: ["property", propertyId],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/properties/{property_id}", { params: { path: { property_id: propertyId } } })),
  });
}

export function usePropertyOptions() {
  return useQuery({
    queryKey: ["properties", "options"],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}
