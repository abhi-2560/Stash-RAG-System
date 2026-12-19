import { ClerkProvider } from "@clerk/nextjs";
import type { Metadata, Viewport } from "next";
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

// Without "cover", iOS reports every env(safe-area-inset-*) as 0.
export const viewport: Viewport = { viewportFit: "cover" };

// Clerk draws borders at about a tenth of colorBorder's strength, which is hard to see. Its own
// rule includes [data-variant], so this must be more specific.
const visibleBorder = { "&&[data-variant]": { border: "1px solid var(--input)" } };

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
  elements: {
    formFieldInput: visibleBorder,
    otpCodeFieldInput: visibleBorder,
    socialButtonsBlockButton: visibleBorder,
  },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`dark ${instrument.variable} ${plexMono.variable} antialiased`}
      suppressHydrationWarning
    >
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html:
              'try{if(localStorage.getItem("theme")==="light")document.documentElement.classList.remove("dark")}catch{}',
          }}
        />
      </head>
      <body>
        <ClerkProvider
          signInUrl="/sign-in"
          signUpUrl="/sign-up"
          signInFallbackRedirectUrl="/start"
          signUpFallbackRedirectUrl="/start"
          afterSignOutUrl="/"
          appearance={appearance}
          localization={{
            signIn: { start: { title: "Log in to rag-lab" } },
            signUp: { start: { title: "Create your rag-lab account" } },
          }}
        >
          {children}
        </ClerkProvider>
      </body>
    </html>
  );
}
