export async function load(path: string) {
  const response = await fetch(process.env.ORIGIN + path);
  return response.json();
}
