"""Organizations on Discover that the public registry of research organizations knows (ROR, ror.org, CC0 data; read 2026-12-23).

Each entry was matched by hand on its website, not by its name: ROR also has a "National Institutes of Health" in Malaysia and an
"LGC" in France. An organization that is not here simply shows no registry line. Pages never call ROR."""

from __future__ import annotations

from typing import NamedTuple


class Organization(NamedTuple):
    ror: str        # the last part of https://ror.org/...
    name: str       # as ROR writes it
    kind: str       # company | nonprofit | government | facility | other
    place: str
    since: int      # year founded, 0 when ROR has none
    site: str


KINDS = {"company": "Company", "nonprofit": "Nonprofit", "government": "Government agency", "facility": "Research facility", "education": "University or college", "healthcare": "Hospital or clinic", "archive": "Archive", "other": "Organization"}
# Employers here whose own business is biotechnology, medicines, diagnostics or the tools for them. "Biotech jobs" means these; the field
# "Biotechnology" is much narrower (re-test 2, finding 1).
BIOTECH = frozenset("""AbbVie|Absci|Altos Labs|Arcadia Science|Axiom Bio|Beam Therapeutics|Calico|Chai Discovery|Colossal Biosciences|Cradle|Dyno Therapeutics|Eikon Therapeutics|Element Biosciences|Enveda|Formation Bio|Freenome|General Proximity|
Generate Biomedicines|Ginkgo Bioworks|Inceptive|insitro|Isomorphic Labs|Kymera Therapeutics|Latent Labs|LGC|Lila Sciences|Lonza|Manifold Bio|Maze Therapeutics|Natera|NewLimit|Noetik|Nurix|Octant Bio|Owkin|PathAI|Prime Medicine|Profluent|Recursion|
Relay Therapeutics|Septerna|Strand Therapeutics|Synthego|Tessera Therapeutics|Trilobio|Twist Bioscience|Ultima Genomics|Valo Health|Xaira Therapeutics""".replace("\n", "").split("|"))
ORGANIZATIONS: dict[str, Organization] = {
    "AbbVie": Organization("02g5p4n58", "AbbVie (United States)", "company", "North Chicago, IL", 2013, "https://www.abbvie.com/"),
    "Administration for Community Living": Organization("00vf4jm23", "Administration for Community Living", "government", "Washington, DC", 2012, "https://acl.gov/"),
    "Air Force Academy": Organization("0055d0g64", "United States Air Force Academy", "government", "Colorado Springs, CO", 1954, "https://www.usafa.af.mil/"),
    "Air Force Office of Scientific Research": Organization("011e9bt93", "United States Air Force Office of Scientific Research", "government", "Arlington, VA", 0, "https://www.afrl.af.mil/AFOSR/"),
    "Air Force Research Laboratory": Organization("02e2egq70", "United States Air Force Research Laboratory", "facility", "Wright-Patterson AFB, OH", 1997, "https://www.afrl.af.mil"),
    "Altos Labs": Organization("05467hx49", "Altos Labs", "company", "San Francisco, CA", 2022, "https://www.altoslabs.com"),
    "Arc Institute": Organization("00wra1b14", "Arc Research Institute", "nonprofit", "Palo Alto, CA", 0, "https://arcinstitute.org"),
    "Arcadia Science": Organization("052zd4v68", "Arcadia Science", "company", "Emeryville, CA", 2021, "https://www.arcadiascience.com"),
    "Beam Therapeutics": Organization("05jqhfh02", "Beam Therapeutics (United States)", "company", "Cambridge, MA", 2017, "https://beamtx.com/"),
    "Bureau of Land Management": Organization("01sy5zn44", "Bureau of Land Management", "government", "Washington, DC", 1849, "https://www.blm.gov"),
    "Calico": Organization("00mrxhs61", "Calico Life Sciences", "company", "San Francisco, CA", 2013, "https://www.calicolabs.com"),
    "CERN": Organization("01ggx4157", "European Organization for Nuclear Research", "facility", "Geneva, Switzerland", 1954, "https://home.cern"),
    "Defense Health Agency": Organization("03df8gj37", "Defense Health Agency", "government", "Falls Church, VA", 2013, "https://www.dha.mil"),
    "Defense Threat Reduction Agency": Organization("04tz64554", "Defense Threat Reduction Agency", "government", "Fort Belvoir, VA", 1998, "https://www.dtra.mil/"),
    "Department of Commerce": Organization("04chq2495", "United States Department of Commerce", "government", "Washington, DC", 1903, "https://www.commerce.gov/"),
    "Department of Defense": Organization("0447fe631", "United States Department of Defense", "government", "Washington, DC", 1947, "https://www.defense.gov"),
    "Department of Defense, Engineer Research and Development Center": Organization("027mhn368", "U.S. Army Engineer Research and Development Center", "facility", "Vicksburg, MS", 1999, "https://www.erdc.usace.army.mil"),
    "Department of Defense, Washington Headquarters Services": Organization("02ey26w09", "Washington Headquarters Services", "government", "Arlington, VA", 1977, "https://www.whs.mil"),
    "Department of Energy, ARPA-E": Organization("03q1rgc19", "Advanced Research Projects Agency - Energy", "government", "Washington, DC", 2009, "https://arpa-e.energy.gov/"),
    "Department of Energy, Office of Science": Organization("00mmn6b08", "Office of Science", "government", "Washington, DC", 1977, "https://www.energy.gov/science/office-science"),
    "Department of Housing and Urban Development": Organization("014a5gx79", "United States Department of Housing and Urban Development", "government", "Washington, DC", 1965, "https://www.hud.gov"),
    "Economic Development Administration": Organization("05kd5e468", "United States Economic Development Administration", "government", "Washington, DC", 1965, "https://www.eda.gov"),
    "Eurofins": Organization("04p977q83", "Eurofins (Luxembourg)", "company", "Luxembourg", 1987, "https://www.eurofins.com/"),
    "Flatiron Health": Organization("0508h6p74", "Flatiron Health (United States)", "company", "New York, NY", 2012, "https://flatiron.com/"),
    "Food and Drug Administration": Organization("034xvzb47", "United States Food and Drug Administration", "government", "Silver Spring, MD", 1906, "https://www.fda.gov/"),
    "Freenome": Organization("03w5jxa69", "Freenome (United States)", "company", "South San Francisco, CA", 2014, "https://www.freenome.com/"),
    "Ginkgo Bioworks": Organization("0311zp875", "Ginkgo Bioworks, Inc. (United States)", "company", "Boston, MA", 2009, "https://www.ginkgo.bio"),
    "insitro": Organization("02evt3n51", "insitro, inc. (United States)", "company", "South San Francisco, CA", 2018, "https://www.insitro.com"),
    "Lonza": Organization("002adfz67", "Lonza (Switzerland)", "company", "Basel, Switzerland", 1897, "https://www.lonza.com/"),
    "NASA": Organization("027ka1x80", "National Aeronautics and Space Administration", "government", "Washington, DC", 1958, "https://www.nasa.gov"),
    "Natera": Organization("02anzyy56", "Natera (United States)", "company", "San Carlos, CA", 2004, "https://www.natera.com/"),
    "National Institute of Standards and Technology": Organization("05xpvk416", "National Institute of Standards and Technology", "government", "Gaithersburg, MD", 1901, "https://www.nist.gov/"),
    "National Institutes of Health": Organization("01cwqze88", "National Institutes of Health", "government", "Bethesda, MD", 1887, "https://www.nih.gov"),
    "National Oceanic and Atmospheric Administration": Organization("02z5nhe81", "National Oceanic and Atmospheric Administration", "government", "Washington, DC", 1970, "https://www.noaa.gov/"),
    "National Science Foundation": Organization("021nxhr62", "U.S. National Science Foundation", "government", "Alexandria, VA", 1950, "https://www.nsf.gov"),
    "Naval Air Systems Command": Organization("054ajk512", "Naval Air Systems Command", "government", "NAS Pax River, MD", 1966, "https://www.navair.navy.mil"),
    "Naval Research Laboratory": Organization("04d23a975", "United States Naval Research Laboratory", "facility", "Washington, DC", 1923, "https://www.nrl.navy.mil/"),
    "Naval Supply Systems Command": Organization("01697cy46", "Naval Supply Systems Command", "government", "Mechanicsburg, PA", 0, "https://www.navsup.navy.mil"),
    "Naval Surface Warfare Center Crane": Organization("04mfmy854", "NSWC Crane Division", "facility", "Crane, IN", 0, "https://www.navsea.navy.mil/Home/Warfare-Centers/NSWC-Crane/"),
    "Naval Surface Warfare Center Dahlgren": Organization("04yrq0159", "NSWC Dahlgren Division", "facility", "Dahlgren, VA", 0, "https://www.navsea.navy.mil/Home/Warfare-Centers/NSWC-Dahlgren/"),
    "Nurix": Organization("05k879m03", "Nurix (United States)", "company", "San Francisco, CA", 2012, "https://www.nurixtx.com/"),
    "Office of Naval Research": Organization("00rk2pe57", "Office of Naval Research", "government", "Arlington, VA", 1946, "https://www.onr.navy.mil/"),
    "PathAI": Organization("04eb71689", "PathAI (United States)", "company", "Brookline, MA", 2016, "https://www.pathai.com/"),
    "Recursion": Organization("05czpzc54", "Recursion (United States)", "company", "Salt Lake City, UT", 2013, "https://www.recursionpharma.com/"),
    "Relay Therapeutics": Organization("02bkgy413", "Relay Therapeutics (United States)", "company", "Cambridge, MA", 2016, "https://relaytx.com/"),
    "Schrödinger": Organization("05a3z6914", "Schrodinger (United States)", "company", "New York, NY", 1990, "https://www.schrodinger.com/"),
    "Scripps Research": Organization("02dxx6824", "Scripps Research Institute", "nonprofit", "San Diego, CA", 1991, "https://www.scripps.edu/"),
    "Synthego": Organization("01a3qdh08", "Synthego (United States)", "company", "Menlo Park, CA", 2012, "https://www.synthego.com/"),
    "Twist Bioscience": Organization("02trmev56", "Twist Bioscience (United States)", "company", "San Francisco, CA", 2013, "https://twistbioscience.com/"),
    "US Army Materiel Command": Organization("011rwyf32", "U.S. Army Materiel Command", "government", "Redstone Arsenal, AL", 1962, "https://www.amc.army.mil"),
    "US Fish and Wildlife Service": Organization("04k7dar27", "United States Fish and Wildlife Service", "government", "Washington, DC", 1940, "https://www.fws.gov"),
    "US Geological Survey": Organization("035a68863", "United States Geological Survey", "government", "Reston, VA", 1879, "https://www.usgs.gov"),
}
