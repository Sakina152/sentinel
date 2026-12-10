import type { Metadata } from "next";
import { KbPage } from "@/components/kb/kb-page";

export const metadata: Metadata = { title: "Knowledge base" };

export default function Page() {
  return <KbPage />;
}
