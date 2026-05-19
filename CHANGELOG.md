# Changelog

## 0.3.0

- Add raster-skeleton backend for complex/branched narrow corridors
- Add raster configuration parameters
- Make `complex_corridor_backend="raster"` the default
- Preserve legitimate dangling corridor arms during skeleton extraction
- Add synthetic branched-corridor demo


## 0.2.0

Major conceptual reset.

- Fill internal polygon rings before graph construction
- Remove contained walkable sub-polygons
- Resolve overlaps using semantic priority
- Add oriented-envelope metrics
- Add `axis_corridor` class for strong linear/rectangular polygons
- Convert axis corridors, crossings, and manual connectors to long-axis lines
- Convert open areas to sparse cross/diagonal mesh
- Export full intermediate QA layers

## 0.1.0

Initial semantic graph scaffold.
