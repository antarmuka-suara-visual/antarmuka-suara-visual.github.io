#!/usr/bin/env python3
"""Node ROS 2 tipis di atas GuideRunner.
  Publish:
    /guide/event  std_msgs/String  JSON event (person_detected, person_engaged, target_lost, target_reacquired, ...)
    /guide/state  std_msgs/String  JSON status berkala: state, target, box, distance
Jalankan dari folder proyek:  python3 ros2/guide_node.py --ros-args -p config:=config.yaml
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import rclpy
import yaml
from rclpy.node import Node
from std_msgs.msg import String

from guide.runner import GuideRunner


class GuideNode(Node):
    def __init__(self):
        super().__init__("guide_camera")
        self.declare_parameter("config", "config.yaml")
        cfg = yaml.safe_load(open(self.get_parameter("config").value))
        self.ev_pub = self.create_publisher(String, "/guide/event", 10)
        self.st_pub = self.create_publisher(String, "/guide/state", 10)
        self.runner = GuideRunner(cfg, on_event=self._on_event)
        self.create_timer(0.0, self._tick)          # jalan secepat kamera/persepsi
        self.create_timer(0.1, self._publish_state)  # status 10 Hz

    def _on_event(self, e):
        self.ev_pub.publish(String(data=json.dumps(e, default=str)))
        self.get_logger().info(e["event"])

    def _tick(self):
        self.runner.step()

    def _publish_state(self):
        self.st_pub.publish(String(data=json.dumps(self.runner.tracker.snapshot(), default=str)))

    def destroy_node(self):
        self.runner.close()
        super().destroy_node()


def main():
    rclpy.init()
    node = GuideNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
