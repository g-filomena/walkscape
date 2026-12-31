walkscape's documentation
=========================

.. image:: before_after.png
   :align: center
   :width: 100%
   :alt: Left: all the walkable lines of OpenStreetMap. Right: the walkscape network, without the
         road centrelines between mapped sidewalks.

Introduction
------------

``walkscape`` is a Python package that supports the extraction of pedestrian networks from
OpenStreetMap data, either provided by the user as GeoPandas GeoDataFrames or directly downloaded
through OSMnx.

.. note::

   ``walkscape`` is in development: the rules, the thresholds and the names of the columns may
   change across versions. It is therefore recommended to indicate the version employed in any
   analysis.

Motivation
----------

In OpenStreetMap, a street can be represented by several parallel lines, namely a carriageway, its
side roads and the sidewalks on each side. When all the walkable lines are employed, the same
street is included two or three times in the network; when only the roads are employed, the
sidewalks that have been mapped are neglected.

``walkscape`` identifies, for each street, the lines that represent where people walk. Where the
sidewalks of a street are mapped, they replace the road centreline; where they are not, the
centreline is kept. The thresholds that vary across cities, such as the width of a street or the
distance between a sidewalk and its road, are derived from the data of the city under analysis.

Installation
------------

.. code-block:: bash

   pip install "walkscape[streets]"

The extra ``streets`` includes `cityImage <https://cityimage.readthedocs.io>`_, which is necessary
to download the data and to build the network. The core install (``pip install walkscape``) only
supports the functions ``street_corridors`` and ``street_isovists``, and the application of the
rules to lines already provided by the user.

Main API areas
--------------

- ``walkscape.from_osm``: download of the OpenStreetMap data, extraction of the pedestrian network,
  and report of the rules applied to each line. *(extra: streets)*
- ``walkscape.streets``: association of the edges with streets and street classes.
- ``walkscape.isovists``: isovist measures along the streets.

Typical use
-----------

.. code-block:: python

   from walkscape.from_osm import pedestrian_network_from_osm

   nodes, edges = pedestrian_network_from_osm(
       (50.0656, 19.9556), "distance_from_point", distance=700)

The :doc:`quickstart` demonstrates the main functions of the library. For more details on the rules,
refer to the :doc:`manual <osm_manual>`; for the parameters of each function, refer to the
:ref:`API reference <api_ref>`.

.. toctree::
   :maxdepth: 1
   :hidden:

   Quickstart <quickstart.md>
   Manual <osm_manual.md>
   API reference <api>
   Changelog <changelog.md>
   About <about.md>
