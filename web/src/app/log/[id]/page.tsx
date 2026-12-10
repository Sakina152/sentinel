import type { Metadata } from "next";
import { Suspense } from "react";
import { LoadingState } from "@/components/states";
import { RecordPage } from "@/components/log/record-page";

export const metadata: Metadata = { title: "Audit record" };

// Log ids are only known at runtime (and demo ids live in the browser), so the id is read inside
// Suspense: the build prerenders a static shell and the record loads on the client.
export default function Page({ params }: PageProps<"/log/[id]">) {
  return (
    <Suspense fallback={<LoadingState label="Loading audit record…" />}>
      {params.then(({ id }) => (
        <RecordPage rawId={id} />
      ))}
    </Suspense>
  );
}
