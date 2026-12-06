function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function getResponseData(error: unknown): unknown {
  if (!isRecord(error) || !isRecord(error.response)) return undefined;
  return error.response.data;
}

function unwrapErrorPayload(data: unknown): unknown {
  if (
    isRecord(data)
    && data.success === false
    && "errors" in data
  ) {
    return data.errors;
  }
  return data;
}

export function getApiErrorPayload(error: unknown): unknown {
  return unwrapErrorPayload(getResponseData(error));
}

function formatMessages(value: unknown): string[] {
  if (typeof value === "string") return value ? [value] : [];
  if (Array.isArray(value)) return value.flatMap(formatMessages);
  if (!isRecord(value)) return [];

  if ("detail" in value) {
    const detail = formatMessages(value.detail);
    if (detail.length) return detail;
  }

  return Object.entries(value).flatMap(([field, nested]) => {
    const messages = formatMessages(nested);
    if (field === "non_field_errors") return messages;
    return messages.map((message) => `${field}: ${message}`);
  });
}

function messageFromData(data: unknown, fallback: string): string {
  const payload = unwrapErrorPayload(data);
  if (isRecord(payload) && "detail" in payload) {
    const detail = formatMessages(payload.detail);
    if (detail.length) return detail.join(" ");
  }
  const messages = formatMessages(payload);
  return messages.length ? messages.join(" | ") : fallback;
}

export function getApiErrorMessage(error: unknown, fallback: string): string {
  return messageFromData(getResponseData(error), fallback);
}

export async function getApiErrorMessageAsync(
  error: unknown,
  fallback: string,
): Promise<string> {
  const data = getResponseData(error);
  if (typeof Blob !== "undefined" && data instanceof Blob) {
    try {
      return messageFromData(JSON.parse(await data.text()), fallback);
    } catch {
      return fallback;
    }
  }
  return messageFromData(data, fallback);
}
