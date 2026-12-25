import { useEffect, useState } from "react";
import axios from "./axios";

export function useSupportContact() {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    axios
      .get("/api/table-service/contact", { signal: controller.signal })
      .then(({ data }) => {
        if (/^https:\/\/wa\.me\/[1-9][0-9]{6,14}$/.test(data.whatsappUrl))
          setUrl(data.whatsappUrl);
      })
      .catch(() => {
        /* No support link when offline or unconfigured. */
      });
    return () => controller.abort();
  }, []);
  return url;
}
