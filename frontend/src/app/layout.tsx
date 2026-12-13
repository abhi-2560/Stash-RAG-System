import { ClerkProvider } from "@clerk/nextjs";
import type { Metadata } from "next";
import { IBM_Plex_Mono, Instrument_Sans } from "next/font/google";
import "./globals.css";

const instrument = Instrument_Sans({ variable: "--font-instrument", subsets: ["latin"] });
const plexMono = IBM_Plex_Mono({
  variable: "--font-plex-mono",
  subsets: ["latin"],
  weight: ["400", "500"],
});

export const metadata: Metadata = {
  title: { default: "rag-lab", template: "%s · rag-lab" },
  description: "Answers from your documents, with sources you can check.",
};

// Clerk's own screens use the app's colors, in light and dark mode.
const appearance = {
  variables: {
    colorBackground: "var(--card)",
    colorForeground: "var(--foreground)",
    colorMutedForeground: "var(--muted-foreground)",
    colorMuted: "var(--muted)",
    colorNeutral: "var(--foreground)",
    colorPrimary: "var(--primary)",
    colorPrimaryForeground: "var(--primary-foreground)",
    colorInput: "var(--background)",
    colorInputForeground: "var(--foreground)",
    colorBorder: "var(--input)",
    colorDanger: "var(--destructive)",
    fontFamily: "var(--font-instrument)",
    borderRadius: "var(--radius)",
  },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${instrument.variable} ${plexMono.variable} antialiased`}>
      <body>
        <ClerkProvider signInUrl="/sign-in" signUpUrl="/sign-up" appearance={appearance}>
          {children}
        </ClerkProvider>
      </body>
    </html>
  );
}
