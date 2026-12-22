"""Interactive ROS 2 / MuJoCo joint control lab, with a display-free test."""
import argparse
import math
import time
from pathlib import Path

import mujoco
import rclpy
from sensor_msgs.msg import JointState
from std_msgs.msg import Float64MultiArray


def command(data, angles):
    if len(angles) != 2 or not all(math.isfinite(v) and abs(v) <= 2.5 for v in angles):
        return False
    data.ctrl[:] = angles
    return True


def check(model, data):
    assert command(data, [0.6, -1.0])
    assert not command(data, [0, math.nan])
    assert not command(data, [3, 0])
    assert not command(data, [0])
    mujoco.mj_step(model, data, nstep=1000)
    assert max(abs(data.qpos - data.ctrl)) < 0.01
    print("MuJoCo", mujoco.__version__, "simulation seconds", data.time, "joints", data.qpos)


def run(model, data):
    import mujoco.viewer

    rclpy.init(args=[])
    node = rclpy.create_node("mujoco_arm")
    pub = node.create_publisher(JointState, "joint_states", 10)

    def receive(msg):
        if not command(data, msg.data):
            node.get_logger().warning("Expected two joint angles within [-2.5, 2.5] radians")

    node.create_subscription(Float64MultiArray, "mujoco/target", receive, 10)
    state = JointState()
    state.name = [model.joint(i).name for i in range(model.njnt)]
    command(data, [-0.45, 1.25])
    try:
        with mujoco.viewer.launch_passive(model, data, show_left_ui=False, show_right_ui=True) as view:
            deadline = time.monotonic()
            while rclpy.ok() and view.is_running():
                rclpy.spin_once(node, timeout_sec=0)
                # Ten 2 ms physics steps per 50 Hz state update.
                mujoco.mj_step(model, data, nstep=10)
                state.header.stamp = node.get_clock().now().to_msg()
                state.position = data.qpos.tolist()
                state.velocity = data.qvel.tolist()
                pub.publish(state)
                view.sync()
                deadline += 10 * model.opt.timestep
                now = time.monotonic()
                time.sleep(max(0, deadline - now))
                deadline = max(deadline, now)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check demo physics without a display")
    parser.add_argument("model", nargs="?", type=Path, help="open your own MJCF in the native MuJoCo viewer")
    args = parser.parse_args()
    if args.model:
        import mujoco.viewer

        mujoco.viewer.launch_from_path(str(args.model.resolve(strict=True)))
    else:
        arm = mujoco.MjModel.from_xml_path(str(Path(__file__).with_name("arm.xml")))
        (check if args.check else run)(arm, mujoco.MjData(arm))
