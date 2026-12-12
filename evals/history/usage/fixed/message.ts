type Usage = {
  input_tokens?: number;
  output_tokens?: number;
  input_tokens_details?: { cached_tokens?: number };
};
type Raw = { content: unknown; status: string; usage?: unknown };

export function message({ content, status, usage }: Raw) {
  if (!usage || typeof usage !== "object" || Array.isArray(usage))
    return { content, status };
  const u = usage as Usage;
  const cacheRead = u.input_tokens_details?.cached_tokens ?? 0;
  return {
    content,
    status,
    usage: {
      input: Math.max(0, (u.input_tokens ?? 0) - cacheRead),
      output: u.output_tokens ?? 0,
      cacheRead,
      cacheWrite: 0,
      cost: 0,
    },
  };
}
