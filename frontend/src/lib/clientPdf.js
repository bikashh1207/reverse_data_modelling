/**
 * Client-side PDF, used when the backend has no headless browser available.
 *
 * The server path is preferred — it renders with the same engine that produces
 * the PNG exports — but a deployment without Chromium should still be able to
 * produce a PDF rather than showing the user a dead button.
 *
 * The SVG is rasterised through a canvas rather than passed to jsPDF directly:
 * jsPDF has no SVG support of its own, and the alternatives all add a much
 * larger dependency to solve a problem the browser already solves.
 */
/** Read width and height off the SVG root, falling back to its viewBox. */
function dimensionsOf(svg) {
  const match = svg.match(/<svg[^>]*>/i)
  const tag = match ? match[0] : ''
  const width = Number((tag.match(/\bwidth="([\d.]+)/) || [])[1])
  const height = Number((tag.match(/\bheight="([\d.]+)/) || [])[1])
  if (width && height) return { width, height }

  const viewBox = (tag.match(/viewBox="([^"]+)"/) || [])[1]
  if (viewBox) {
    const parts = viewBox.split(/[\s,]+/).map(Number)
    if (parts.length === 4) return { width: parts[2], height: parts[3] }
  }
  return { width: 1200, height: 800 }
}

function rasterise(svg, scale) {
  const { width, height } = dimensionsOf(svg)
  const blob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' })
  const url = URL.createObjectURL(blob)

  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => {
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(width * scale)
      canvas.height = Math.round(height * scale)
      const context = canvas.getContext('2d')
      // Without this the transparent SVG background comes out black in the PDF.
      context.fillStyle = '#ffffff'
      context.fillRect(0, 0, canvas.width, canvas.height)
      context.drawImage(image, 0, 0, canvas.width, canvas.height)
      URL.revokeObjectURL(url)
      resolve({ dataUrl: canvas.toDataURL('image/png'), width, height })
    }
    image.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('The diagram could not be rasterised in this browser.'))
    }
    image.src = url
  })
}

export async function svgToPdf(svg, filename, { scale = 2 } = {}) {
  // Imported on demand: jsPDF and its rasterising dependencies are a third of
  // the bundle, and most sessions never reach this fallback at all.
  const { jsPDF } = await import('jspdf')
  const { dataUrl, width, height } = await rasterise(svg, scale)

  const landscape = width >= height
  const pdf = new jsPDF({
    orientation: landscape ? 'landscape' : 'portrait',
    unit: 'pt',
    format: 'a4',
  })

  const pageWidth = pdf.internal.pageSize.getWidth()
  const pageHeight = pdf.internal.pageSize.getHeight()
  const margin = 24
  // Fit to the page without distorting: one scale factor, both axes.
  const factor = Math.min((pageWidth - margin * 2) / width, (pageHeight - margin * 2) / height)
  const drawWidth = width * factor
  const drawHeight = height * factor

  pdf.addImage(
    dataUrl,
    'PNG',
    (pageWidth - drawWidth) / 2,
    (pageHeight - drawHeight) / 2,
    drawWidth,
    drawHeight,
  )
  pdf.save(filename)
}
