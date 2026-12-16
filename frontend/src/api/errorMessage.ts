import { isAxiosError } from "axios";

function formatErrors(value: unknown): string {
  if (typeof value === "string") return value.trim();
  if (Array.isArray(value)) return value.map(formatErrors).filter(Boolean).join(", ");
  if (!value || typeof value !== "object") return "";

  return Object.entries(value).flatMap(([field, nested]) => {
    const message = formatErrors(nested);
    if (!message) return [];
    return field === "detail" || field === "non_field_errors"
      ? [message]
      : [`${field}: ${message}`];
  }).join(" | ");
}

export function getApiErrorMessage(error: unknown, fallback: string, responseData?: unknown): string {
  if (!isAxiosError<unknown>(error)) return fallback;
  const data = responseData ?? error.response?.data;
  if (data && typeof data === "object" && !Array.isArray(data)) {
    if ("detail" in data) {
      const message = formatErrors(data.detail);
      if (message) return message;
    }
    if ("errors" in data) return formatErrors(data.errors) || fallback;
  }
  return formatErrors(data) || fallback;
}

export async function getBlobApiErrorMessage(error: unknown, fallback: string): Promise<string> {
  if (isAxiosError(error) && error.response?.data instanceof Blob) {
    try {
      const text = await error.response.data.text();
      return getApiErrorMessage(error, fallback, JSON.parse(text) as unknown);
    } catch {
      return fallback;
    }
  }
  return getApiErrorMessage(error, fallback);
}
