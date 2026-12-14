import ReactMarkdown, { type Components, type Options } from "react-markdown";
import remarkGfm from "remark-gfm";
import { cn } from "@/lib/utils";

// One "~" is left alone, since "~5 minutes" is common and not meant as crossed out.
const remarkPlugins: Options["remarkPlugins"] = [[remarkGfm, { singleTilde: false }]];

// This text comes from untrusted documents, or from a model that has read them. Links are
// shown as plain text and images are dropped: either could send data to another site.
const safe: Components = {
  a: ({ children }) => <>{children}</>,
  table: ({ children }) => (
    <div className="overflow-x-auto" tabIndex={0}>
      <table>{children}</table>
    </div>
  ),
};

/** Pass components and plugins that don't change between renders. */
export function Markdown({
  children,
  className,
  components,
  rehypePlugins,
}: {
  children: string;
  className?: string;
  components?: Components;
  rehypePlugins?: Options["rehypePlugins"];
}) {
  return (
    <div className={cn("markdown min-w-0 wrap-anywhere", className)}>
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins}
        disallowedElements={["img"]}
        components={{ ...components, ...safe }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
