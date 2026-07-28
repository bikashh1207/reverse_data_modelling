import { useCallback, useEffect, useMemo, useState } from 'react'
import ReactFlow, {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
} from 'reactflow'
import 'reactflow/dist/style.css'

import api from '../services/api.js'
import { MODEL_THEME, findingsFor, toGraph } from '../lib/modelGraph.js'
import { layoutGraph } from '../lib/layout.js'
import CrowsFootMarkers, { MARKER_MANY, MARKER_ONE } from './CrowsFootMarkers.jsx'
import DetailSidebar from './DetailSidebar.jsx'
import EntityNode from './EntityNode.jsx'

import RelationshipsModal from './RelationshipsModal.jsx'

const NODE_TYPES = { entity: EntityNode }

/**
 * The toolbar leaves a gap on the right for the view switch, which is rendered
 * as an overlay by the parent. Two components render this bar — one inside the
 * React Flow provider and one outside it — and keeping the switch in a single
 * place stops it appearing to jump when the view changes.
 */
function Toolbar({ kind, controls, nodeCount, edgeCount, onOpenRelationships }) {
  const theme = MODEL_THEME[kind]

  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-white px-3 py-2 pr-48">
      <span className={`chip ${theme.chip}`}>{theme.label}</span>
      <span className="text-xs text-slate-500">
        {nodeCount} {kind === 'cdm' ? 'concepts' : 'entities'} &middot;{' '}
        <button
          type="button"
          onClick={onOpenRelationships}
          className="font-medium text-indigo-600 underline hover:text-indigo-800 transition-colors"
          title="Click to view full relationship details modal"
        >
          {edgeCount} relationships
        </button>
      </span>
      <div className="ml-auto flex items-center gap-1">{controls}</div>
    </div>
  )
}

/** The interactive canvas. Split out so it can sit inside ReactFlowProvider. */
function Canvas({ kind, model, profile, selectedId, onSelect, onOpenRelationships }) {
  const [direction, setDirection] = useState('LR')
  const [nodes, setNodes, onNodesChange] = useNodesState([])
  const [edges, setEdges, onEdgesChange] = useEdgesState([])
  const { fitView } = useReactFlow()

  const graph = useMemo(() => toGraph(kind, model, profile), [kind, model, profile])
  const theme = MODEL_THEME[kind]

  useEffect(() => {
    const positioned = layoutGraph(graph.nodes, graph.edges, direction)

    setNodes(
      positioned.map((node) => ({
        id: node.id,
        type: 'entity',
        position: node.position,
        data: {
          ...node,
          kind,
          findingCount: findingsFor(profile, node.id).filter((f) => f.severity !== 'info').length,
        },
      })),
    )

    setEdges(
      graph.edges.map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        label: edge.label,
        type: 'smoothstep',
        markerStart: edge.type === 'one-to-one' ? MARKER_ONE : MARKER_MANY,
        markerEnd: MARKER_ONE,
        animated: false,
        style: {
          stroke: '#94a3b8',
          strokeWidth: 1.4,
          strokeDasharray: edge.dashed ? '4 3' : undefined,
        },
        labelStyle: { fontSize: 10, fill: '#475569' },
        labelBgStyle: { fill: '#ffffff', fillOpacity: 0.9 },
        labelBgPadding: [4, 2],
        labelBgBorderRadius: 3,
        data: edge,
      })),
    )

    const timer = setTimeout(() => fitView({ padding: 0.15, duration: 300 }), 60)
    return () => clearTimeout(timer)
  }, [graph, direction, kind, profile, setNodes, setEdges, fitView])

  const selected = useMemo(
    () => graph.nodes.find((node) => node.id === selectedId) || null,
    [graph.nodes, selectedId],
  )

  const onNodeClick = useCallback((_, node) => onSelect(node.id), [onSelect])

  return (
    <div className="flex h-full flex-col">
      <Toolbar
        kind={kind}
        nodeCount={graph.nodes.length}
        edgeCount={graph.edges.length}
        onOpenRelationships={onOpenRelationships}
        controls={
          <>
            <button
              type="button"
              onClick={() => setDirection(direction === 'LR' ? 'TB' : 'LR')}
              className="btn-secondary !px-2 !py-1 !text-xs"
              title="Switch between left-to-right and top-to-bottom layout"
            >
              {direction === 'LR' ? 'Horizontal' : 'Vertical'}
            </button>
            <button
              type="button"
              onClick={() => fitView({ padding: 0.15, duration: 300 })}
              className="btn-secondary !px-2 !py-1 !text-xs"
            >
              Fit
            </button>
          </>
        }
      />
      <div className="flex flex-1 overflow-hidden">
        <div className="relative flex-1">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onNodeClick={onNodeClick}
            onPaneClick={() => onSelect(null)}
            nodeTypes={NODE_TYPES}
            defaultEdgeOptions={{ markerEnd: { type: MarkerType.Arrow } }}
            minZoom={0.1}
            maxZoom={2}
            proOptions={{ hideAttribution: true }}
            fitView
          >
            <Background color="#cbd5e1" gap={18} size={1} />
            <Controls showInteractive={false} />
            <MiniMap
              pannable
              zoomable
              nodeColor={() => theme.header}
              nodeStrokeColor={() => theme.accent}
              maskColor="rgba(241,245,249,0.7)"
              className="!bottom-2 !right-2"
            />
          </ReactFlow>
        </div>
        <DetailSidebar
          kind={kind}
          node={selected}
          findings={selected ? findingsFor(profile, selected.id) : []}
          onClose={() => onSelect(null)}
        />
      </div>
    </div>
  )
}

/** The server-rendered SVG, which is what matches the reference diagrams. */
function ReferenceView({ kind, nodeCount, edgeCount, onOpenRelationships }) {
  const [svg, setSvg] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let cancelled = false
    setSvg(null)
    setError(null)
    api
      .chartSvg(kind)
      .then((markup) => !cancelled && setSvg(markup))
      .catch((exc) => !cancelled && setError(exc))
    return () => {
      cancelled = true
    }
  }, [kind])

  return (
    <div className="flex h-full flex-col">
      <Toolbar
        kind={kind}
        nodeCount={nodeCount}
        edgeCount={edgeCount}
        onOpenRelationships={onOpenRelationships}
        controls={
          <span className="text-[11px] text-slate-400">
            Server-rendered, laid out to match the reference
          </span>
        }
      />
      <div className="flex-1 overflow-auto bg-white p-6">
        {error && (
          <p className="text-sm text-red-600">
            The reference diagram could not be rendered: {error.message}
          </p>
        )}
        {!svg && !error && <p className="text-sm text-slate-400">Rendering&hellip;</p>}
        {svg && (
          // The markup comes from this application's own chart endpoint, which
          // builds the SVG element by element — not from user input.
          <div className="[&_svg]:h-auto [&_svg]:max-w-full" dangerouslySetInnerHTML={{ __html: svg }} />
        )}
      </div>
    </div>
  )
}

/**
 * An ER diagram with two views of the same model.
 *
 * The interactive view is for exploring: pan, zoom, click into an entity. The
 * reference view is the server-rendered SVG, which is laid out to match the
 * supplied reference diagrams exactly and is what you would put in a document.
 * Neither is a substitute for the other, so both are offered rather than one
 * being chosen on the user's behalf.
 */
export default function ERDiagram({ kind, model, profile, selectedId, onSelect }) {
  const [view, setView] = useState('interactive')
  const [ownSelection, setOwnSelection] = useState(null)
  const [showRelModal, setShowRelModal] = useState(false)
  const graph = useMemo(() => toGraph(kind, model, profile), [kind, model, profile])

  // Selection can be driven from outside — the entity list next to the diagram
  // does exactly that — but the component still works on its own.
  const activeId = selectedId !== undefined ? selectedId : ownSelection
  const select = onSelect || setOwnSelection

  if (!model) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-slate-400">
        No {kind.toUpperCase()} generated yet.
      </div>
    )
  }

  return (
    <div className="h-full">
      <CrowsFootMarkers />
      {view === 'interactive' ? (
        <ReactFlowProvider>
          <div className="relative h-full">
            <Canvas
              kind={kind}
              model={model}
              profile={profile}
              selectedId={activeId}
              onSelect={select}
              onOpenRelationships={() => setShowRelModal(true)}
            />
            <ViewToggleOverlay view={view} onView={setView} />
          </div>
        </ReactFlowProvider>
      ) : (
        <div className="relative h-full">
          <ReferenceView
            kind={kind}
            nodeCount={graph.nodes.length}
            edgeCount={graph.edges.length}
            onOpenRelationships={() => setShowRelModal(true)}
          />
          <ViewToggleOverlay view={view} onView={setView} />
        </div>
      )}

      <RelationshipsModal
        isOpen={showRelModal}
        onClose={() => setShowRelModal(false)}
        kind={kind}
        model={model}
        profile={profile}
        onSelectEntity={select}
      />
    </div>
  )
}

function ViewToggleOverlay({ view, onView }) {
  return (
    <div className="absolute right-3 top-2 z-10 flex rounded-md border border-slate-300 bg-white p-0.5">
      {['interactive', 'reference'].map((option) => (
        <button
          key={option}
          type="button"
          onClick={() => onView(option)}
          className={`rounded px-2 py-1 text-xs capitalize transition-colors ${
            view === option ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-100'
          }`}
        >
          {option}
        </button>
      ))}
    </div>
  )
}
