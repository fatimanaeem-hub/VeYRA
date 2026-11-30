"""Shared by every script: the 22 features and the training weights."""
import numpy as np

FEATURES = ['spd_mismatch', 'spd_mismatch_mean_w10', 'acl_mismatch', 'implied_acl', 'move_hed_diff', 'kin_pred_err', 'kin_err_mean_w10', 'dist_moved', 'dt', 'spd_std_w', 'spd', 'acl', 'spd_zero_while_moving', 'same_as_prev', 'spd_repeat_run', 'msg_rate_w', 'copies_other', 'nn_dist', 'rcv_ratio', 'road_edge', 'road_edge_jump', 'hed_vs_lane']


def weights(d):
    """Each source (VEYRA, NextGen) counts half; inside a source, honest and attack readings
    count half each, and every attack type counts the same."""
    w = np.zeros(len(d))
    for src, s in d.groupby("source"):
        hon = s.label == 0
        w[s.index[hon]] = 0.25 / hon.sum()
        att = s[~hon]
        k = att.attack_type.nunique()
        for _, a in att.groupby("attack_type"):
            w[a.index] = 0.25 / k / len(a)
    return w * len(d)
