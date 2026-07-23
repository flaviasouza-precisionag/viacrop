# Architecture

ViaCrop separates acquisition, road preparation, probe generation, metadata collection,
and derived-network construction into independent, auditable stages.

## Reliability principles

- region-level processing isolation;
- resumable metadata CSV output;
- bounded Step 3 and Step 4 parallelism;
- automatic Step 4 dependency handling;
- output-based skip logic;
- portable configuration through environment variables;
- GeoPackage and CSV outputs for interoperability.

## Geographic hierarchy

```text
continent / country / processing-region
```

This supports official administrative regions and operational subdivisions derived from
Geofabrik leaf extracts.
