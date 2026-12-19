"use client";

import { useMutation } from "@tanstack/react-query";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ErrorText } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { unwrap, useApi, type Answer } from "@/lib/api";
import { cn } from "@/lib/utils";

type Rating = Answer["rating"];

/** Whether an answer helped. Choosing the same one again takes it back. */
export function Feedback({
  slug,
  answer,
  onRated,
}: {
  slug: string;
  answer: Answer;
  onRated: (rating: Rating) => void;
}) {
  const api = useApi();
  const [step, setStep] = useState<"comment" | "thanks" | null>(null);
  const [comment, setComment] = useState("");

  const rate = useMutation({
    mutationFn: (body: { rating: Rating; comment?: string }) =>
      unwrap(
        api.PUT("/tenants/{tenant_slug}/queries/{query_id}/feedback", {
          params: { path: { tenant_slug: slug, query_id: answer.id } },
          body,
        }),
      ),
    onSuccess: (_, { rating, comment }) => {
      onRated(rating);
      setStep(rating !== -1 ? null : comment ? "thanks" : "comment");
    },
  });
  const rating = rate.isPending ? rate.variables.rating : answer.rating;

  function send(event: FormEvent) {
    event.preventDefault();
    if (comment.trim()) rate.mutate({ rating: -1, comment: comment.trim() });
  }

  const choices = [
    [1, ThumbsUp, "This answer helped"],
    [-1, ThumbsDown, "This answer didn't help. Org admins will see it"],
  ] as const;

  return (
    <div className="mt-5 max-w-prose">
      <div role="group" aria-label="Did this answer help?" className="flex gap-1">
        {choices.map(([value, Icon, label]) => (
          <Button
            key={value}
            variant="ghost"
            size="icon-sm"
            aria-label={label}
            title={label}
            aria-pressed={rating === value}
            disabled={rate.isPending}
            onClick={() => rate.mutate({ rating: rating === value ? null : value })}
            className={cn("text-muted-foreground", rating === value && "text-primary bg-accent")}
          >
            <Icon className={cn(rating === value && "fill-current")} />
          </Button>
        ))}
      </div>
      <p role="status" className={step ? "text-muted-foreground mt-2 text-sm" : undefined}>
        {step === "comment" && "Thanks. Org admins can now see this answer in Insights."}
        {step === "thanks" && "Thanks. Your comment was sent to your org admins."}
      </p>
      {step === "comment" && (
        <form onSubmit={send} className="mt-2 space-y-2">
          <Textarea
            aria-label="What was wrong with it?"
            placeholder="What was wrong with it? (optional)"
            rows={2}
            maxLength={1000}
            className="min-h-14"
            value={comment}
            onChange={(event) => setComment(event.target.value)}
          />
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={!comment.trim() || rate.isPending}>
              Send comment
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setStep(null)}>
              Skip
            </Button>
          </div>
        </form>
      )}
      {rate.error && <ErrorText error={rate.error} />}
    </div>
  );
}
