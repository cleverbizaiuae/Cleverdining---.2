import { memo, useEffect, useState, type ImgHTMLAttributes } from "react";
import { cn } from "clsx-for-tailwind";
import { PLACEHOLDER_IMAGE_URL, resolveMediaUrl } from "../lib/media";

type OptimizedImageProps = Omit<ImgHTMLAttributes<HTMLImageElement>, "src" | "loading" | "decoding"> & {
  src?: string | null;
  fallbackSrc?: string;
  eager?: boolean;
};

function OptimizedImageBase({
  src,
  fallbackSrc = PLACEHOLDER_IMAGE_URL,
  eager = false,
  className,
  onError,
  ...props
}: OptimizedImageProps) {
  const [failed, setFailed] = useState(false);
  const [retryCount, setRetryCount] = useState(0);
  const primarySrc = resolveMediaUrl(src, fallbackSrc);
  const separator = primarySrc.includes("?") ? "&" : "?";
  const retrySrc = /^https?:/i.test(primarySrc)
    ? `${primarySrc}${separator}cb_image_retry=1`
    : primarySrc;
  const resolvedSrc = failed ? fallbackSrc : retryCount > 0 ? retrySrc : primarySrc;

  useEffect(() => {
    setFailed(false);
    setRetryCount(0);
  }, [src, fallbackSrc]);

  return (
    <img
      {...props}
      src={resolvedSrc}
      className={cn("bg-slate-100", className)}
      loading={eager ? "eager" : "lazy"}
      decoding="async"
      fetchPriority={eager ? "high" : "low"}
      onError={(event) => {
        if (!failed && retryCount === 0 && retrySrc !== primarySrc) {
          setRetryCount(1);
          return;
        }
        if (!failed) {
          setFailed(true);
          onError?.(event);
        }
      }}
    />
  );
}

export const OptimizedImage = memo(OptimizedImageBase);
