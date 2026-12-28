import sys
import tempfile
import struct
import unittest
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "rsl_rl"))
from pose_mesh_video import MeshRenderer, load_meshes, rotation_xyzw


class PoseMeshTests(unittest.TestCase):
    def test_xyzw_rotation(self):
        q = [0., 0., np.sqrt(.5), np.sqrt(.5)]
        np.testing.assert_allclose(rotation_xyzw(q) @ [1.,0.,0.], [0.,1.,0.], atol=1e-10)

    def test_mesh_scale_origin_and_actual_motion(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            # A single binary STL triangle, reused by the 11 synthetic link definitions.
            (p/"triangle.stl").write_bytes(bytes(80)+struct.pack("<I",1)+
              struct.pack("<12fH", 0,0,1, 0,0,0, 1,0,0, 0,1,0, 0))
            names = ["base_link"] + [f"link_{i}" for i in range(10)]
            links = ''.join(f'<link name="{n}"><collision><origin xyz="0.1 0 0"/>'
                            '<geometry><mesh filename="package://BipedAssembly2_description/triangle.stl" '
                            'scale="0.2 0.2 0.2"/></geometry></collision></link>' for n in names)
            urdf = p/"robot.urdf"
            urdf.write_text("<robot>"+links+"</robot>")
            meshes = load_meshes(urdf, p)
            np.testing.assert_allclose(meshes["base_link"][0][0,1], [.3,0,0])
            renderer = MeshRenderer(meshes)
            poses = {n: (np.array([0.,0.,.2+i*.03]), [0,0,0,1]) for i,n in enumerate(names)}
            first = renderer.render(poses)
            poses["link_9"] = (np.array([.2,.3,.5]), [0,0,0,1])
            second = renderer.render(poses)
            self.assertEqual(first.shape, (480,640,3))
            self.assertEqual(first.dtype, np.uint8)
            self.assertGreater(np.count_nonzero(first != second), 100)
            with self.assertRaises(ValueError):
                renderer.render({"base_link": poses["base_link"]})


if __name__ == "__main__":
    unittest.main()
