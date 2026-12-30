"""Giro de un hueso sobre un eje global (aros de giro del editor de poses). Sin Qt.

Las poses son (rot (n,3) grados, pos (n,3) m) respecto al reposo, igual que las claves de las animaciones."""
import math

import numpy as np

from app.shape.rig.skeleton import euler_matrix, pose_frames


def locals_from(rot):
    return np.array([euler_matrix(*r) for r in rot])


def euler_from(R):
    """Ángulos (rx, ry, rz) en grados de R = Rz·Ry·Rx."""
    sy = -R[2, 0]
    ry = math.asin(max(-1.0, min(1.0, sy)))
    if abs(sy) < 0.99999:
        rx, rz = math.atan2(R[2, 1], R[2, 2]), math.atan2(R[1, 0], R[0, 0])
    else:                                        # bloqueo de cardán: todo el giro en Z
        rx, rz = 0.0, math.atan2(-R[0, 1], R[1, 1])
    return np.degrees([rx, ry, rz])


def about(axis, degrees):
    axis = np.asarray(axis, np.float64)
    axis = axis / max(np.linalg.norm(axis), 1e-12)
    a = math.radians(degrees)
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def rotate_world(sk, rot0, pos0, bone, axis, degrees):
    """Pose que resulta de girar 'degrees' el hueso 'bone' sobre su pivote alrededor del eje global 'axis' (sus hijos le siguen)."""
    rot = rot0.copy()
    local = locals_from(rot)
    Rg, _ = pose_frames(sk, local, pos0)
    p = sk.parents[bone]
    Rp = np.eye(3) if p < 0 else Rg[p]
    rot[bone] = euler_from(Rp.T @ about(axis, degrees) @ Rp @ local[bone])
    return rot
