walkscape's documentation
=========================

.. image:: before_after.png
   :align: center
   :width: 100%
   :alt: The same streets twice: every walkable line of OpenStreetMap, and the walkscape network,
         without the road centrelines between drawn sidewalks.

Introduction
------------

``walkscape`` is a Python package that builds pedestrian networks from OpenStreetMap which follow
the sidewalks, not the roads. Where the sidewalks of a street are drawn, they are the network and
the road they belong to goes; where they are not, the road stays, because it is the best
description there is of where people walk. Every line says which rule removed it, or why it was
kept.

The rules hold for any city. Distances are in metres, and the ones that change from place to
place, such as how wide a street is, are read from the city's own data.

Installation
------------

.. code-block:: bash

   pip install "walkscape[streets]"

Python 3.10 or later. The extra ``streets`` brings
`cityImage <https://cityimage.readthedocs.io>`_, which downloads the data and joins the lines into
a network. Leave it out only for ``street_corridors`` or the isovists alone, or for the rules on
lines you already have.

Main API areas
--------------

- ``walkscape.from_osm``: the pedestrian network from OpenStreetMap, the downloads it needs, and
  what the rules made of every line. *(extra: streets)*
- ``walkscape.streets``: the street each edge belongs to, and its class.
- ``walkscape.isovists``: how open each street is, from what can be seen at points along it.

Typical use
-----------

.. code-block:: python

   from walkscape.from_osm import pedestrian_network_from_osm

   nodes, edges = pedestrian_network_from_osm(
       (50.0656, 19.9556), "distance_from_point", distance=700)

The :doc:`quickstart` goes on from here, the :doc:`manual <osm_manual>` says how every line is
decided, and the :ref:`API reference <api_ref>` lists every function and option.

.. toctree::
   :maxdepth: 1
   :hidden:

   Quickstart <quickstart.md>
   Manual <osm_manual.md>
   API reference <api>
   Changelog <changelog.md>
   About <about.md>
