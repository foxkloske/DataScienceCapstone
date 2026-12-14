"""Compact, order-independent signatures for the four approved roadway layers."""
import hashlib
import geopandas as gpd
import pandas as pd

LAYERS = ['retained_network', 'independent_streets', 'corridor_segments', 'missing_genericid']

def framework_signature(package):
    result = {}
    for layer in LAYERS:
        frame = gpd.read_file(package, layer=layer)
        # Stable row identity preserves duplicate source records and every attribute.
        frame = frame.sort_values('FrameworkRowID').reset_index(drop=True)
        geometry = frame.geometry.to_wkb(hex=True)
        attributes = pd.DataFrame(frame.drop(columns=frame.geometry.name))
        attributes = attributes.reindex(sorted(attributes.columns), axis=1)
        attributes['geometry_wkb'] = geometry
        digest = hashlib.sha256(pd.util.hash_pandas_object(attributes, index=False).values.tobytes()).hexdigest()
        result[layer] = {'rows': len(frame), 'crs': frame.crs.to_wkt(),
                         'columns': list(attributes.columns), 'sha256': digest}
    return result
