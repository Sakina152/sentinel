import type { Metadata } from "next";
import { ReviewPage } from "@/components/review/review-page";

export const metadata: Metadata = { title: "Reviewer console" };

export default function Page() {
  return <ReviewPage />;
}
