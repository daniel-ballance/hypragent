type Raw = { content: unknown; status: string; usage?: unknown };

export function message(raw: Raw) {
  const u = raw.usage as any;
  return {
    content: raw.content,
    status: raw.status,
    usage: {
      input: u?.input_tokens ?? 0,
      output: u?.output_tokens ?? 0,
      cacheRead: u?.input_tokens_details?.cached_tokens ?? 0,
      cacheWrite: 0,
      cost: 0,
    },
  };
}
