import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock
from urllib.error import HTTPError

import aircraft_info as info


class AircraftInfoTests(unittest.TestCase):
    def test_bulk_import(self):
        aircraft=gzip.compress(b"C01234;C-TEST;B789;00;Boeing 787-9;2019;Example Owner;\ninvalid;none;none;00;none;none;none;\n")
        airline=b'1,"Example Air",\\N,"XY","XYZ","EXAMPLE","Canada","Y"\n'
        fetch=MagicMock()
        fetch.return_value.__enter__.return_value.read.side_effect=[aircraft,airline]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"aircraft.sqlite3"
            self.assertEqual(info.build_database(path,fetch),1)
            db=info.LocalDatabase(path)
            self.assertEqual(db.lookup("c01234")["model"],"Boeing 787-9")
            self.assertEqual(db.lookup("c01234")["registration"],"C-TEST")
            self.assertEqual(db.airline("XYZ123"),("Example Air","XY"))
            self.assertEqual(db.lookup("~c01234"),{})
            enrich=info.Enrichment(db)
            data=enrich.details(dict(hex="c01234",flight="XYZ123"))
            self.assertEqual(data["flight_number"],"XY123~")
            self.assertEqual(data["airline"],"Example Air")
            self.assertEqual(data["type_code"],"B789")
            self.assertNotIn("route",data)
            db.close()

    def test_online_fields_and_validation(self):
        fetch=MagicMock()
        response=fetch.return_value.__enter__.return_value
        response.read.return_value=json.dumps(dict(hex="C01234",registration="C-TEST",
            manufacturer="Boeing",type="787-9",icao_type_code="B789",
            registered_owner="Example Owner",images=dict(full="https://example.com/photo",photographer="Test"))).encode()
        result=info.api_lookup("aircraft","c01234",fetch,key="test-key")
        self.assertEqual(result["type_code"],"B789")
        self.assertEqual(result["photo"],"https://example.com/photo")
        self.assertEqual(fetch.call_args[0][0].full_url,info.API+"/aircraft/C01234")
        response.read.return_value=json.dumps(dict(callsign="ACA123",origin=dict(iata="YYZ",name="Toronto"),
            destination=dict(iata="YVR",name="Vancouver"),updated_at="2025-01-01")).encode()
        result=info.api_lookup("routes","ACA123",fetch)
        self.assertEqual(result["route"],"YYZ-YVR")
        self.assertEqual(result["origin"],"Toronto")
        with self.assertRaises(ValueError): info.api_lookup("routes","ACA456",fetch)
        self.assertEqual(info.api_lookup("aircraft","../../etc",fetch),{})
        fetch.side_effect=HTTPError(info.API,404,"not found",{},None)
        self.assertEqual(info.api_lookup("routes","ACA123",fetch),{})

    def test_cache_selection_and_missing_data(self):
        local=Mock()
        local.lookup.return_value={}
        local.airline.return_value=("Air Canada","AC")
        enrich=info.Enrichment(local)
        a=dict(hex="c01234",flight="ACA123",t="B789")
        self.assertEqual(enrich.candidate([a],100),("routes","ACA123"))
        enrich.store("routes","ACA123",{},now=100,ttl=10)
        self.assertEqual(enrich.candidate([a],101),("aircraft","C01234"))
        self.assertEqual(enrich.candidate([a],110),("routes","ACA123"))
        enrich.pending=("aircraft","C01234")
        self.assertIsNone(enrich.candidate([a],111))
        self.assertEqual(enrich.details(a)["type_code"],"B789")
        self.assertEqual(enrich.details(a)["flight_number"],"AC123~")
        self.assertEqual(enrich.details(dict(a,flight="ACA12A"))["flight_number"],"ACA12A")

if __name__=="__main__":
    unittest.main()
