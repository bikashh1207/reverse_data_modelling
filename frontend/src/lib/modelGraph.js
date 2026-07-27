/**
 * Normalise a PDM, LDM, or CDM into one graph shape.
 *
 * The three models describe the same warehouse at different altitudes, and the
 * diagram component should not have to know which one it is holding. Everything
 * model-specific — what counts as an attribute, how a relationship is phrased —
 * is decided here, once.
 */

export const MODEL_THEME = {
  pdm: {
    label: 'Physical',
    accent: '#2563eb',
    header: '#dbeafe',
    border: '#93c5fd',
    ring: 'ring-blue-500',
    text: 'text-blue-700',
    chip: 'bg-blue-100 text-blue-800',
  },
  ldm: {
    label: 'Logical',
    accent: '#16a34a',
    header: '#dcfce7',
    border: '#86efac',
    ring: 'ring-green-500',
    text: 'text-green-700',
    chip: 'bg-green-100 text-green-800',
  },
  cdm: {
    label: 'Conceptual',
    accent: '#d97706',
    header: '#fef3c7',
    border: '#fcd34d',
    ring: 'ring-amber-500',
    text: 'text-amber-700',
    chip: 'bg-amber-100 text-amber-800',
  },
  odm: {
    label: 'Ontology',
    accent: '#9333ea',
    header: '#f3e8ff',
    border: '#d8b4fe',
    ring: 'ring-purple-500',
    text: 'text-purple-700',
    chip: 'bg-purple-100 text-purple-800',
  },
}

/** How many attributes a node card shows before it starts counting. */
export const VISIBLE_ROWS = 8

const CARDINALITY = {
  'one-to-many': '1:N',
  'one-to-one': '1:1',
  'many-to-many': 'N:M',
}

/** Keys first, then the rest — a card with eight audit columns says nothing. */
function keysFirst(rows) {
  return [...rows].sort((a, b) => {
    const rank = (row) => (row.isPrimaryKey ? 0 : row.isForeignKey ? 1 : 2)
    return rank(a) - rank(b)
  })
}

function pdmGraph(model, profile) {
  const rowCounts = profile?.row_counts || {}

  const nodes = (model.entities || []).map((entity) => {
    const rows = (entity.columns || []).map((column) => ({
      name: column.name,
      type: column.data_type,
      isPrimaryKey: column.is_primary_key,
      isForeignKey: column.is_foreign_key,
      required: column.mode === 'REQUIRED',
      references: column.references,
      description: column.description,
      provenance: column.key_provenance,
    }))
    const count = entity.row_count ?? rowCounts[entity.name] ?? null

    return {
      id: entity.name,
      title: entity.name,
      subtitle: entity.schema,
      badge: entity.is_junction ? 'bridge' : null,
      rows: keysFirst(rows),
      meta: [
        count != null && `${count.toLocaleString()} rows`,
        entity.partition_column && `partitioned by ${entity.partition_column}`,
        entity.clustering_fields?.length &&
          `clustered on ${entity.clustering_fields.join(', ')}`,
      ].filter(Boolean),
    }
  })

  const edges = (model.relationships || []).map((rel, index) => ({
    id: `e${index}`,
    source: rel.from_entity,
    target: rel.to_entity,
    label: CARDINALITY[rel.type] || rel.type,
    detail: `${rel.from_entity}.${rel.from_column} → ${rel.to_entity}.${rel.to_column}`,
    // A heuristic key is a guess and should not look like a declared fact.
    dashed: rel.provenance === 'heuristic',
    type: rel.type,
  }))

  return { nodes, edges }
}

function ldmGraph(model) {
  const nodes = (model.entities || []).map((entity) => {
    const rows = (entity.attributes || []).map((attribute) => ({
      name: attribute.name,
      type: attribute.logical_type,
      isPrimaryKey: attribute.is_primary_key,
      isForeignKey: attribute.is_foreign_key,
      required: attribute.required,
      description: attribute.description,
      sourceColumn: attribute.source_column,
    }))

    return {
      id: entity.name,
      title: entity.name,
      subtitle: entity.domain || null,
      badge: entity.is_junction ? 'bridge' : null,
      rows: keysFirst(rows),
      definition: entity.definition,
      meta: [
        entity.source_entity && `from ${entity.source_entity}`,
        entity.normalization_note,
      ].filter(Boolean),
    }
  })

  const edges = (model.relationships || []).map((rel, index) => ({
    id: `e${index}`,
    source: rel.from_entity,
    target: rel.to_entity,
    label: rel.label || CARDINALITY[rel.type] || rel.type,
    detail: [rel.from_attribute, rel.to_attribute].filter(Boolean).join(' → '),
    type: rel.type,
  }))

  return { nodes, edges }
}

function cdmGraph(model) {
  const nodes = (model.concepts || []).map((concept) => ({
    id: concept.name,
    title: concept.name,
    subtitle: concept.domain || null,
    // A concept has attribute names and nothing else — no types, by design.
    rows: (concept.attributes || []).map((name) => ({ name, type: null })),
    definition: concept.definition,
    meta: concept.source_entities?.length
      ? [`collapsed from ${concept.source_entities.join(', ')}`]
      : [],
  }))

  const edges = (model.relationships || []).map((rel, index) => ({
    id: `e${index}`,
    source: rel.from,
    target: rel.to,
    label: rel.label,
    detail: rel.cardinality,
    type: rel.cardinality === 'N:M' ? 'many-to-many' : 'one-to-many',
  }))

  return { nodes, edges }
}

function odmGraph(model) {
  const nodes = (model.classes || []).map((cls) => {
    // Find datatype properties for this class
    const props = (model.datatype_properties || [])
      .filter((dp) => dp.domain === cls.id)
      .map((dp) => ({
        name: dp.name,
        type: dp.range.replace('xsd:', ''),
        isPrimaryKey: dp.is_primary_key,
        required: !dp.is_nullable,
      }))

    return {
      id: cls.name,
      title: cls.name,
      subtitle: cls.label,
      badge: 'owl:Class',
      rows: keysFirst(props),
      definition: cls.description,
      meta: [`URI: ${model.base_uri || ''}${cls.name}`],
    }
  })

  const edges = (model.object_properties || []).map((op, index) => {
    const sourceName = op.domain.replace(':', '')
    const targetName = op.range.replace(':', '')
    return {
      id: `e${index}`,
      source: sourceName,
      target: targetName,
      label: op.predicate,
      detail: `${sourceName} --[${op.predicate}]--> ${targetName}`,
      type: op.cardinality || 'one-to-many',
    }
  })

  return { nodes, edges }
}

export function toGraph(kind, model, profile) {
  if (!model) return { nodes: [], edges: [] }
  if (kind === 'pdm') return pdmGraph(model, profile)
  if (kind === 'ldm') return ldmGraph(model)
  if (kind === 'cdm') return cdmGraph(model)
  if (kind === 'odm') return odmGraph(model)
  return cdmGraph(model)
}

/** Findings for one entity, so the diagram can show where the data disagrees. */
export function findingsFor(profile, entityName) {
  if (!profile?.findings) return []
  const prefix = `${entityName}.`.toLowerCase()
  return profile.findings.filter((finding) => {
    const target = (finding.target || '').toLowerCase()
    return target === entityName.toLowerCase() || target.startsWith(prefix)
  })
}
