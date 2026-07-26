/**
 * Crow's-foot markers, defined once for the whole document.
 *
 * React Flow ships arrow and arrow-closed markers only. ER notation needs the
 * three-pronged "many" and the single bar for "one", so they are defined here
 * and referenced by id from the edge definitions. SVG markers resolve by id
 * across the document, so one hidden <svg> serves every diagram on the page.
 *
 * Two details that are easy to get wrong and produce no visible marker at all:
 *
 * 1. React Flow wraps whatever it is given in ``url('#…')``, so these must be
 *    bare ids. A pre-wrapped value comes out as ``url('#url(#id)')``.
 * 2. Nodes are HTML elements painted above the edge layer, and an edge ends on
 *    the node's border. Marker content drawn behind the endpoint therefore
 *    disappears under the card. Each ``refX`` below is chosen so the symbol
 *    lands on the edge side of the border, where it can be seen.
 */
export const MARKER_MANY = 'rdm-crowsfoot'
export const MARKER_ONE = 'rdm-one'
export const MARKER_ZERO_OR_MANY = 'rdm-crowsfoot-optional'

const STROKE = '#64748b'

export default function CrowsFootMarkers() {
  return (
    <svg className="absolute h-0 w-0 overflow-hidden" aria-hidden="true">
      <defs>
        {/* "Many", used at the child end. The three prongs touch the entity and
            the apex points along the line, which is the standard reading. */}
        <marker
          id={MARKER_MANY}
          markerWidth="12"
          markerHeight="14"
          refX="0"
          refY="7"
          orient="auto"
          markerUnits="userSpaceOnUse"
        >
          <path d="M0,1 L11,7 M0,7 L11,7 M0,13 L11,7" fill="none" stroke={STROKE} strokeWidth="1.3" />
        </marker>

        {/* "Zero or many": the same fan with a circle for the optional side. */}
        <marker
          id={MARKER_ZERO_OR_MANY}
          markerWidth="20"
          markerHeight="14"
          refX="0"
          refY="7"
          orient="auto"
          markerUnits="userSpaceOnUse"
        >
          <path d="M0,1 L11,7 M0,7 L11,7 M0,13 L11,7" fill="none" stroke={STROKE} strokeWidth="1.3" />
          <circle cx="15" cy="7" r="3.2" fill="#fff" stroke={STROKE} strokeWidth="1.3" />
        </marker>

        {/* "One", used at the parent end: a single bar across the line, set back
            from the border so it is not hidden by the entity card. */}
        <marker
          id={MARKER_ONE}
          markerWidth="16"
          markerHeight="14"
          refX="14"
          refY="7"
          orient="auto"
          markerUnits="userSpaceOnUse"
        >
          <path d="M6,1 L6,13" fill="none" stroke={STROKE} strokeWidth="1.6" />
        </marker>
      </defs>
    </svg>
  )
}
