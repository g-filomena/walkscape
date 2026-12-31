.. _api_ref:

walkscape API reference
=======================

This page documents the public API. walkscape leaves OpenStreetMap downloads and the joining of
lines into a network to cityImage and OSMnx, and geometries to GeoPandas and Shapely. Internal
helpers are not listed.

Pedestrian networks from OpenStreetMap
--------------------------------------

.. currentmodule:: walkscape.from_osm

``pedestrian_network_from_osm`` downloads an area and builds its network in one call;
``pedestrian_osm_status`` says what was decided for every line. They need the ``streets`` extra.

.. autosummary::
   :toctree: api/

   pedestrian_network_from_osm
   pedestrian_network_from_osm_features
   pedestrian_osm_features
   pedestrian_osm_status

Downloads
---------

.. autosummary::
   :toctree: api/

   highways_from_osm
   buildings_from_osm
   crossings_from_osm

Steps on their own
------------------

.. autosummary::
   :toctree: api/

   split_at_junctions
   pedestrian_status

Streets
-------

.. currentmodule:: walkscape.streets

.. autosummary::
   :toctree: api/

   label_streets
   street_corridors

Isovists
--------

.. currentmodule:: walkscape.isovists

.. autosummary::
   :toctree: api/

   street_isovists
   isovist_measures
