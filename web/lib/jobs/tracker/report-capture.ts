export async function readChunkedReportPage<Page>(
  chunkCount: number,
  readChunk: (index: number) => Promise<string>,
): Promise<Page> {
  if (!Number.isSafeInteger(chunkCount) || chunkCount < 1) {
    throw new Error('Report chunks are unavailable')
  }
  const decoder = new TextDecoder()
  let page = ''
  for (let index = 0; index < chunkCount; index += 1) {
    const encoded = await readChunk(index)
    const binary = atob(encoded)
    const bytes = Uint8Array.from(binary, (character) =>
      character.charCodeAt(0),
    )
    page += decoder.decode(bytes, { stream: true })
  }
  page += decoder.decode()
  return JSON.parse(page) as Page
}
