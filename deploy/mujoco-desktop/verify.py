"""Exercise rendering and ROS 2 on a disposable lab session with the demo running."""
import time

import mujoco
import numpy as np
import rclpy
from sensor_msgs.msg import JointState
from std_msgs.msg import Float64MultiArray


def verify_render():
    model = mujoco.MjModel.from_xml_path("/opt/mujoco-lab/arm.xml")
    data = mujoco.MjData(model)
    with mujoco.Renderer(model, height=240, width=320) as renderer:
        def render():
            mujoco.mj_forward(model, data)
            renderer.update_scene(data)
            return renderer.render().copy()

        before = render()
        data.ctrl[:] = [0.7, -1.2]
        mujoco.mj_step(model, data, nstep=600)
        after = render()
        changed = np.count_nonzero(np.any(before != after, axis=2))
        print("Changed pixels", changed, "RGB standard deviation", round(float(after.std()), 2))
        assert changed > 300 and after.std() > 5


def verify_control():
    rclpy.init()
    node = rclpy.create_node("mujoco_lab_test")
    samples = []
    node.create_subscription(JointState, "joint_states", samples.append, 10)
    pub = node.create_publisher(Float64MultiArray, "mujoco/target", 10)

    def wait_until(predicate):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
            if predicate():
                return
        raise TimeoutError(f"ROS 2 timeout with {len(samples)} samples and {pub.get_subscription_count()} listeners")

    try:
        wait_until(lambda: len(samples) > 2 and pub.get_subscription_count() > 0)
        assert samples[-1].name == ["shoulder", "elbow"]
        for angles in [[0.8, -1.1], [-0.45, 1.25]]:
            samples.clear()
            pub.publish(Float64MultiArray(data=angles))
            wait_until(lambda target=angles: samples and np.allclose(samples[-1].position, target, atol=0.02))
            print("Target", angles, "measured", list(samples[-1].position))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    verify_render()
    verify_control()
